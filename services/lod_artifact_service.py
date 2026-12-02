"""Independently validate and atomically promote metadata formats.

The manifest is private recovery state, never a record attachment. Retrying this
operation does not create a remote draft or execute a renderer or upload.
"""
import hashlib
import json
import os
from pathlib import Path
from flask import current_app, has_app_context
from services.edm_service import EDM_SCHEMA_VERSION
from services.local_edm_validator_client import expected_validator_identity, validator_identity_mismatches
from services.lod_reliability import FORMATS, assert_public_document, atomic_write, digest, pinned_templates

FILENAMES = dict(edm='edm.xml', iiif='iiif.json', mets='mets.xml', cidoc_crm='cidoc-crm.xml', jsonld='metadata.jsonld')
EDM_POLICY_KEYS = ('LOCAL_EDM_VALIDATOR_REQUIRED', 'ENABLE_LOCAL_EDM_VALIDATION', 'ENABLE_METIS_VALIDATION',
                   'LOCAL_EDM_VALIDATOR_URL', 'METIS_SANDBOX_URL', 'ENABLE_XSD_VALIDATION',
                   'expected_validator_identity')


def _requests_validator(config):
    return config.get('LOCAL_EDM_VALIDATOR_REQUIRED', False) or config.get(
        'ENABLE_LOCAL_EDM_VALIDATION', config.get('ENABLE_METIS_VALIDATION', True),
    )


def lod_record_is_finalized(record_status):
    return str(record_status or '').strip().lower() in {'published', 'done', 'submitted', 'completed'}


def current_record_context(hdpc_path, record_id):
    from services.hdpc_schema_service import connect_hdpc
    from services.edm_service import EdmService
    with connect_hdpc(hdpc_path) as conn:
        row = conn.execute('SELECT zenodo_record_id, record_metadata_json, is_sandbox, zenodo_doi FROM zenodo_records WHERE record_id = ?', (int(record_id),)).fetchone()
    if not row or not row[0]:
        raise ValueError('Create a Zenodo draft before regenerating metadata.')
    payload = json.loads(row[1] or '{}')
    service = EdmService()
    # Construct the public origin from the saved environment; never reuse an
    # authenticated draft link in public metadata.
    public = {'id': row[0], 'links': {'html': 'https://sandbox.zenodo.org' if row[2] else 'https://zenodo.org'}}
    reserved = (payload.get('metadata') or {}).get('prereserve_doi') or {}
    return {'id': str(row[0]), 'doi': payload.get('doi') or reserved.get('doi') or row[3] or None,
            'links': {'html': service.get_record_html_url(public)},
            'metadata': {'prereserve_doi': reserved},
            'files': [{'key': item.get('key') or item.get('filename'), 'size': item.get('size', 0)}
                      for item in service._normalize_zenodo_files(payload)]}


def record_context_changed(manifest, hdpc_path, record_id):
    def identity(record):
        from services.edm_service import EdmService
        return (str(record.get('id') or ''), record.get('doi') or (record.get('metadata') or {}).get('prereserve_doi', {}).get('doi') or '',
                EdmService().get_record_html_url(record))
    try:
        return identity(manifest['request']['record']) != identity(current_record_context(hdpc_path, record_id))
    except (ValueError, KeyError, TypeError, AttributeError):
        return True


def grouped_entities(hdpc_path, record_id):
    from services.hdpc_schema_service import connect_hdpc, table_exists
    with connect_hdpc(hdpc_path, readonly=True) as conn:
        if not table_exists(conn.cursor(), 'deposit_record_layout'):
            return []
        rows = conn.execute("""SELECT e.entity_key FROM record_entities e JOIN deposit_record_layout d USING(record_id)
            WHERE e.record_id=? AND d.layout='grouped' ORDER BY e.entity_key""", (record_id,))
        return [row[0] for row in rows]


def entity_files(hdpc_path, record_id, entity_key):
    """Select the assigned payload and its exact uploaded keys, excluding generated metadata."""
    from services.hdpc_schema_service import connect_hdpc
    import sqlite3
    with connect_hdpc(hdpc_path, readonly=True, row_factory=sqlite3.Row) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT s.filename, s.absolute_path, s.size_bytes, ef.file_purpose, r.deposit_key
            FROM record_entity_files ef JOIN record_files_map r USING(record_id,file_id)
            JOIN source_files s USING(file_id)
            WHERE ef.record_id=? AND ef.entity_key=? AND r.upload_status NOT IN ('disabled','removal_pending')
            AND COALESCE(s.pipeline_source,'')!='lod_generation' ORDER BY ef.file_id""", (record_id, entity_key))]


def _scope_xml(standard, content, record_url, entity_key, record):
    """Bind the primary description to its entity and retain the deposit as its host."""
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(content.encode(), parser)
    subject = record_url + '#subject-' + hashlib.sha256(entity_key.encode()).hexdigest()[:24]
    if standard == 'edm':
        edm = '{http://www.europeana.eu/schemas/edm/}'
        rdf = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
        chos = root.findall(edm + 'ProvidedCHO')
        aggregations = root.findall('{http://www.openarchives.org/ore/terms/}Aggregation')
        if len(chos) != 1 or len(aggregations) != 1:
            raise ValueError('Grouped EDM requires one ProvidedCHO and one Aggregation per entity.')
        chos[0].set(rdf + 'about', subject)
        aggregations[0].set(rdf + 'about', subject + '-aggregation')
        for link in aggregations[0].findall(edm + 'aggregatedCHO'):
            link.set(rdf + 'resource', subject)
        doi = record.get('doi') or (record.get('metadata') or {}).get('prereserve_doi', {}).get('doi')
        host_ids = {record_url, str(record['id']), str(doi or ''), 'https://doi.org/' + str(doi or '')}
        replaced = False
        for node in list(chos[0]):
            if node.tag == '{http://purl.org/dc/elements/1.1/}identifier' and (node.text or '') in host_ids:
                if replaced:
                    chos[0].remove(node)
                else:
                    node.text = entity_key
                    replaced = True
            if node.tag == '{http://www.w3.org/2002/07/owl#}sameAs' and node.get(rdf + 'resource') in host_ids:
                chos[0].remove(node)
    else:
        mods = '{http://www.loc.gov/mods/v3}'
        root.set('OBJID', subject)
        for entry in root.iter(mods + 'mods'):
            host = etree.Element(mods + 'relatedItem', type='host')
            for node in list(entry.findall(mods + 'identifier')):
                if node.get('type') in ('doi', 'zenodo'):
                    host.append(node)
            if len(host):
                entry.append(host)
            etree.SubElement(entry, mods + 'identifier', type='uri').text = subject
    return etree.tostring(root, encoding='unicode')


def _snapshot_stage(entity_key):
    if entity_key is None:
        return 'lod_generation'
    return 'lod_generation:' + hashlib.sha256(entity_key.encode()).hexdigest()


def _file_scope(entity_key, record_id):
    if entity_key is None:
        return '', ()
    return ' AND file_id IN (SELECT file_id FROM record_entity_files WHERE record_id=? AND entity_key=?)', (record_id, entity_key)


def load_record_manifest(hdpc_path, record_id, entity_key=None):
    """Read private recovery state even if the output directory was lost."""
    from services.hdpc_schema_service import connect_hdpc, table_exists
    root = Path(hdpc_path).resolve().parent / 'outputs' / f'record-{int(record_id)}'
    with connect_hdpc(hdpc_path) as conn:
        row = conn.execute("SELECT payload_json FROM zenodo_record_snapshots WHERE record_id = ? AND snapshot_stage = ? ORDER BY snapshot_id DESC LIMIT 1", (int(record_id), _snapshot_stage(entity_key))).fetchone() if table_exists(conn.cursor(), 'zenodo_record_snapshots') else None
    if row:
        saved = json.loads(row[0])
        path = root / saved['directory'] / 'lod-generation.json'
        if not path.resolve().is_relative_to(root) or path.parent == root:
            raise ValueError('The metadata report is outside this record')
        return path, complete_format_states(saved['manifest'])
    if entity_key is not None:
        return None, None
    paths = list(root.glob('*/lod-generation.json'))
    if not paths:
        return None, None
    if len(paths) != 1 or not paths[0].resolve().is_relative_to(root):
        raise ValueError('Ambiguous metadata report')
    return paths[0], complete_format_states(json.loads(paths[0].read_text(encoding='utf-8')))


def validation_policy():
    policy = {}
    if has_app_context():
        policy = {key: current_app.config.get(key) for key in EDM_POLICY_KEYS if key != 'expected_validator_identity'}
        if _requests_validator(current_app.config) and (expected := expected_validator_identity(current_app.config)):
            policy['expected_validator_identity'] = expected
    from services.iiif_validation import PROFILE_VERSION
    policy['iiif_profile'] = PROFILE_VERSION
    return policy


def _generation_fingerprint(specification, policy):
    return digest(json.dumps({'request': specification, 'validation_policy': policy}, sort_keys=True, default=str))


def _policy_changed_for_format(captured, current, standard):
    if not isinstance(captured, dict):
        return captured != current
    keys = {'edm': EDM_POLICY_KEYS, 'iiif': ('iiif_profile',)}.get(standard, ())
    return any(captured.get(key) != current.get(key) for key in keys)


def policy_error(manifest, standard, status):
    policy = validation_policy()
    if not policy:
        return None
    captured = manifest.get('validation_policy')
    legacy_changed = captured is None and manifest.get('fingerprint') and manifest['fingerprint'] != _generation_fingerprint(manifest.get('request'), policy)
    if (captured is not None and _policy_changed_for_format(captured, policy, standard)) or legacy_changed:
        return 'Validation requirements changed. Revalidate metadata before continuing.'
    report = status.get('validation') or {}
    if standard == 'edm':
        details = report.get('details') or {}
        remote = details.get('remote') or {}
        expected = policy.get('expected_validator_identity') or {}
        request_remote = _requests_validator(current_app.config) if has_app_context() else False
        schema_version = (details.get('xsd') or {}).get('schema_version')
        if (schema_version is not None or (request_remote and expected)) and schema_version != EDM_SCHEMA_VERSION:
            return 'The EDM schema release changed or is missing from the report. Revalidate metadata before continuing.'
        if policy.get('LOCAL_EDM_VALIDATOR_REQUIRED') and remote.get('valid') is not True:
            return 'Required EDM validation is missing. Revalidate metadata before continuing.'
        if request_remote and validator_identity_mismatches(expected, remote.get('validator_identity')):
            return 'The saved EDM validator build or schema differs from the configured release. Revalidate metadata before continuing.'
    return None


def reconcile_disabled_formats(hdpc_path, record_id, options, entity_key=None):
    """Retire disabled attachments locally; remote removal is retried during sync."""
    from services.hdpc_schema_service import connect_hdpc
    with connect_hdpc(hdpc_path) as conn:
        scope, params = _file_scope(entity_key, record_id)
        for standard, filename in FILENAMES.items():
            if options.get(f'generate_{standard}', True):
                continue
            conn.execute("""UPDATE record_files_map SET upload_status = CASE
                WHEN upload_status IN ('uploaded', 'validation_pending_uploaded', 'removal_pending')
                     OR COALESCE(zenodo_file_id, '') != '' THEN 'removal_pending' ELSE 'disabled' END
                WHERE record_id = ? AND file_id IN
                (SELECT file_id FROM source_files WHERE pipeline_source = 'lod_generation' AND filename = ?)""" + scope,
                (int(record_id), filename, *params))


def complete_format_states(manifest):
    """Unattempted formats remain visible and retryable after an interruption."""
    if not isinstance(manifest, dict) or not isinstance(manifest.get('request'), dict):
        raise ValueError('Invalid metadata report')
    if not isinstance(manifest['request'].get('record'), dict) or not isinstance(manifest['request'].get('options', {}), dict):
        raise ValueError('Invalid metadata generation settings')
    formats = manifest.setdefault('formats', {})
    if not isinstance(formats, dict) or any(not isinstance(status, dict) for status in formats.values()):
        raise ValueError('Invalid metadata format report')
    for standard in FORMATS:
        if standard not in formats:
            enabled = (manifest.get('request', {}).get('options') or {}).get(f'generate_{standard}', True)
            formats[standard] = {'status': 'pending' if enabled else 'skipped_disabled', 'success': not enabled}
    return manifest


def record_lod_readiness(hdpc_path, record_id, *, check_current_policy=True, entity_key=None):
    """Read artifact readiness. Finalized records can be viewed using saved validation."""
    from services.hdpc_schema_service import connect_hdpc
    keys = grouped_entities(hdpc_path, record_id) if entity_key is None else []
    if keys:
        reports = [record_lod_readiness(hdpc_path, record_id, check_current_policy=check_current_policy,
                                        entity_key=key) for key in keys]
        blocked = [r for r in reports if not r['ready']]
        pending = sum(r['pending_upload_count'] for r in reports)
        return {'available': any(r['available'] for r in reports), 'ready': not blocked,
                'blocked_formats': sorted({f for r in reports for f in r['blocked_formats']}),
                'record_changed': any(r['record_changed'] for r in reports),
                'recovery_message': next((r['recovery_message'] for r in reports if r['recovery_message']), None),
                'revalidation_required': any(r['revalidation_required'] for r in reports),
                'blocked_file_count': sum(r['blocked_file_count'] for r in reports), 'pending_upload_count': pending,
                'state': 'blocked' if blocked else 'upload_required' if pending else 'uploaded'}
    root = Path(hdpc_path).resolve().parent / 'outputs' / f'record-{int(record_id)}'
    blocked_formats = []
    revalidation_required = False
    record_changed = False
    manifest = None
    recovery_message = None
    try:
        path, manifest = load_record_manifest(hdpc_path, record_id, entity_key)
        if manifest:
            record_changed = record_context_changed(manifest, hdpc_path, record_id)
            for standard, status in manifest['formats'].items():
                if status.get('status') == 'skipped_disabled':
                    continue
                intact = False
                if standard in FILENAMES and status.get('success') and (status.get('validation') or {}).get('valid') is True:
                    artifact = path.parent / FILENAMES[standard]
                    intact = artifact.resolve().is_relative_to(root) and artifact.is_file() and digest(artifact.read_bytes()) == status.get('sha256')
                policy_issue = policy_error(manifest, standard, status) if check_current_policy else None
                revalidation_required = revalidation_required or bool(policy_issue)
                if record_changed or policy_issue or (not intact and manifest.get('request', {}).get('lod_policy', 'required') == 'required'):
                    blocked_formats.append(standard)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        blocked_formats.append('metadata report')
        recovery_message = 'The saved metadata report is unreadable. Start a new pipeline run to regenerate metadata.'
    with connect_hdpc(hdpc_path) as conn:
        scope, params = _file_scope(entity_key, record_id)
        scope = scope.replace(' AND file_id IN', ' AND rfm.file_id IN')
        rows = conn.execute('SELECT rfm.upload_status, sf.pipeline_source FROM record_files_map rfm LEFT JOIN source_files sf ON sf.file_id = rfm.file_id WHERE rfm.record_id = ?' + scope, (int(record_id), *params)).fetchall()
    if not manifest and any(row[1] == 'lod_generation' and row[0] != 'disabled' for row in rows):
        blocked_formats.append('metadata report')
        recovery_message = recovery_message or 'The saved metadata report is missing. Start a new pipeline run to regenerate metadata.'
    if record_changed:
        recovery_message = 'The Zenodo draft changed. Regenerate metadata to update its record links before continuing.'
    blocked_files = sum(str(row[0]).startswith('validation_pending') for row in rows)
    pending_files = sum(row[0] not in ('uploaded', 'disabled') and not str(row[0]).startswith('validation_pending') for row in rows)
    ready = not blocked_formats and not blocked_files
    return {'available': bool(manifest), 'ready': ready, 'blocked_formats': list(dict.fromkeys(blocked_formats)),
            'record_changed': record_changed, 'recovery_message': recovery_message,
            'revalidation_required': revalidation_required, 'blocked_file_count': blocked_files, 'pending_upload_count': pending_files,
            'state': 'blocked' if not ready else 'upload_required' if pending_files else 'uploaded'}


def generate_artifacts(output_dir, specification, register, progress=None, *, hdpc_path=None, record_id=None):
    manifest_path = os.path.join(output_dir, 'lod-generation.json')
    current_policy = validation_policy()
    if hdpc_path is not None and record_id is not None:
        reconcile_disabled_formats(hdpc_path, record_id, specification['options'], specification.get('entity_key'))
    def save_manifest(manifest):
        if hdpc_path is not None and record_id is not None:
            from services.hdpc_schema_service import connect_hdpc
            root = Path(hdpc_path).resolve().parent / 'outputs' / f'record-{int(record_id)}'
            directory = Path(output_dir).resolve().relative_to(root)
            if not directory.parts:
                raise ValueError('Metadata outputs need a directory within this record')
            with connect_hdpc(hdpc_path) as conn:
                stage = _snapshot_stage(specification.get('entity_key'))
                conn.execute("DELETE FROM zenodo_record_snapshots WHERE record_id = ? AND snapshot_stage = ?", (int(record_id), stage))
                conn.execute("INSERT INTO zenodo_record_snapshots (record_id, snapshot_stage, payload_json) VALUES (?, ?, ?)",
                             (int(record_id), stage, json.dumps({'directory': str(directory), 'manifest': manifest}, default=str)))
        atomic_write(manifest_path, json.dumps(manifest, indent=2, default=str))
    fingerprint = _generation_fingerprint(specification, current_policy)
    try:
        with open(manifest_path, encoding='utf-8') as stream:
            previous = complete_format_states(json.load(stream))
    except (OSError, ValueError):
        previous = {}
    previous_policy = previous.get('validation_policy')
    previous_fingerprint = previous.get('fingerprint')
    same_request = previous_fingerprint == fingerprint or (
        isinstance(previous_policy, dict) and previous_fingerprint == _generation_fingerprint(specification, previous_policy)
    )
    previous_formats = {}
    if same_request:
        cached = previous.get('previous_formats')
        if isinstance(cached, dict):
            previous_formats.update({key: value for key, value in cached.items() if isinstance(value, dict)})
        previous_formats.update({key: value for key, value in previous['formats'].items() if value.get('success')})
        if previous_policy is not None:
            previous_formats = {key: value for key, value in previous_formats.items()
                                if not _policy_changed_for_format(previous_policy, current_policy, key)}
    manifest = complete_format_states({'version': 1, 'fingerprint': fingerprint, 'request': specification, 'validation_policy': current_policy, 'formats': {},
                                      'previous_formats': previous_formats})
    save_manifest(manifest)
    outputs = {}
    options = specification['options']
    with pinned_templates(specification.get('templates')):
        for index, standard in enumerate(FORMATS):
            if progress:
                try:
                    progress(standard, index, len(FORMATS))
                except Exception:
                    current_app.logger.warning('Metadata progress update unavailable')
            status = {'status': 'pending', 'success': False}
            manifest['formats'][standard] = status
            if not options.get(f'generate_{standard}', True):
                status.update(status='skipped_disabled', success=True)
            else:
                path = os.path.join(output_dir, FILENAMES[standard])
                try:
                    old = previous_formats.get(standard) or {}
                    old_validation = old.get('validation') or {}
                    current_edm_schema = standard != 'edm' or (
                        ((old_validation.get('details') or {}).get('xsd') or {}).get('schema_version') == EDM_SCHEMA_VERSION
                    )
                    if (old.get('success') and current_edm_schema and old_validation.get('valid') is True
                            and not policy_error(manifest, standard, old) and old.get('sha256')
                            and old.get('sha256') == old_validation.get('sha256') and os.path.isfile(path)):
                        with open(path, 'rb') as stream:
                            unchanged = digest(stream.read()) == old['sha256']
                        if unchanged:
                            register(path, old_validation)
                            status.update(old, reused=True)
                            outputs[standard] = path
                            save_manifest(manifest)
                            continue
                    metadata = specification['metadata'][standard]
                    kwargs = dict(main_file_key=specification['main_file_key'], additional_files=specification['additional_files'])
                    record = specification['record']
                    entity_key = specification.get('entity_key')
                    if entity_key:
                        from services.edm_service import EdmService
                        from services.dataset_integrity_service import build_zenodo_direct_file_url
                        record = {**record, 'entity_key': entity_key}
                        record_url = EdmService().get_record_html_url(record)
                        if standard == 'iiif':
                            from services.deposit_layout_service import scoped_attachment_key
                            file_key = scoped_attachment_key(entity_key, 'iiif.json')
                            public_id = build_zenodo_direct_file_url(record_url.startswith('https://sandbox.zenodo.org/'),
                                                                    record['id'], file_key)
                            resource = record_url + '/iiif/' + file_key.removesuffix('-iiif.json')
                            metadata = {**metadata, 'iiif_manifest_id': public_id, 'iiif_grouped_entity': True,
                                        'iiif_canvas_id': resource + '/canvas/1', 'iiif_scene_id': resource + '/scene/1',
                                        'iiif_annotation_page_id': resource + '/page/1', 'iiif_annotation_id': resource + '/annotation/1'}

                    if standard in ('cidoc_crm', 'jsonld'):
                        from services.linked_data_service import generate_linked_data, validate_linked_data
                        content = generate_linked_data(metadata, record, **kwargs)[standard][1]
                        generation = {'content': content, 'validation': validate_linked_data(content, standard)}
                    else:
                        kwargs['allow_placeholder_thumbnail'] = specification['allow_placeholder_thumbnail']
                        template_id = (specification.get('templates') or {}).get(standard, {}).get('id') or (specification.get('template_ids') or {}).get(standard) or metadata.get(f'{standard}_template_id')
                        if standard == 'edm':
                            generation = current_app.edm_service.generate_edm_xml_with_report(metadata, record, template_id, validate=False, **kwargs)
                            if entity_key:
                                generation['content'] = _scope_xml('edm', generation['content'], record_url, entity_key, record)
                            generation['validation'] = current_app.edm_service.validate_edm_document(
                                generation['content'], metadata=metadata, include_remote=_requests_validator(current_app.config),
                            )
                        elif standard == 'iiif':
                            generation = current_app.iiif_service.generate_iiif_manifest_with_report(metadata, record, template_id, validate=False, **kwargs)
                            generation['validation'] = generation.get('validation') or current_app.iiif_service.validate_iiif_manifest(generation['content'])
                        else:
                            generation = current_app.mets_service.generate_mets_xml_with_report(metadata, record, template_id, validate=False, **kwargs)
                            if entity_key:
                                generation['content'] = _scope_xml('mets', generation['content'], record_url, entity_key, record)
                                generation['validation'] = None
                            generation['validation'] = generation.get('validation') or current_app.mets_service.validate_mets_xml(generation['content'])
                    validation = generation.get('validation')
                    if not isinstance(validation, dict) or validation.get('valid') is not True:
                        status['validation'] = validation if isinstance(validation, dict) else {'valid': False, 'errors': ['No validation report was returned']}
                        label = 'METS/MODS' if standard == 'mets' else standard.upper()
                        raise ValueError(f'{label} validation failed. Review the validation report and retry.')
                    issue = policy_error(manifest, standard, {'validation': validation})
                    if issue:
                        status['validation'] = validation
                        raise ValueError(issue)
                    content = generation['content']
                    assert_public_document(content)
                    sha256 = digest(content)
                    validation = {**validation, 'sha256': sha256, 'standard': standard}
                    atomic_write(path, content)
                    register(path, validation)
                    status.update(status='generated', success=True, path=path, sha256=sha256, validation=validation,
                                  minimum_viable_applied=bool(generation.get('minimum_viable_applied')),
                                  adjustments=generation.get('adjustments', []))
                    outputs[standard] = path
                except Exception as exc:
                    status.update(status='failed', error=str(exc))
            save_manifest(manifest)
    # Final snapshot includes every requested format.
    save_manifest(manifest)
    if progress:
        try:
            progress(None, len(FORMATS), len(FORMATS))
        except Exception:
            current_app.logger.warning('Metadata progress update unavailable')
    return outputs, manifest


def suspend_previous_artifacts(hdpc_path, record_id, entity_key=None):
    """Old outputs cannot remain pending while their replacement is unverified."""
    from services.hdpc_schema_service import connect_hdpc
    with connect_hdpc(hdpc_path) as conn:
        scope, params = _file_scope(entity_key, record_id)
        conn.execute("""UPDATE record_files_map SET upload_status = CASE
                        WHEN upload_status IN ('uploaded', 'validation_pending_uploaded') THEN 'validation_pending_uploaded'
                        ELSE 'validation_pending' END
                        WHERE record_id = ? AND upload_status NOT IN ('disabled', 'removal_pending') AND file_id IN
                        (SELECT file_id FROM source_files WHERE pipeline_source = 'lod_generation')""" + scope, (int(record_id), *params))
