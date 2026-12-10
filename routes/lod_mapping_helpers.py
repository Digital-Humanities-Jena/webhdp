import os
import json
from typing import Any, Dict

from services.zenodo_metadata_normalizer import explicit_zenodo_access_error, normalize_zenodo_metadata


def has_non_empty_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) > 0
    return True


def saved_session_msf_path(session, profile):
    """Find the active or staged worksheet inside this session."""
    from services.lod_reliability import session_metadata_path

    profile_path = profile.get('file_path')
    if profile_path and os.path.exists(profile_path):
        return session_metadata_path(profile_path, session)
    roots = [session.session_dir, os.path.dirname(session.hdpc_path or '')]
    for root in filter(None, roots):
        for extension in ('.xlsx', '.xls', '.csv'):
            candidate = session_metadata_path(os.path.join(root, 'uploads', f'upload.msf{extension}'), session)
            if candidate:
                return candidate
    return None


def merge_non_empty_metadata(base: Dict[str, Any], overrides: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base or {})
    for key, value in (overrides or {}).items():
        if has_non_empty_value(value):
            merged[key] = value
    return merged


def infer_row_fallback_title(row: Any, msf_profile: Dict[str, Any]) -> str:
    filename_column = ""
    if isinstance(msf_profile, dict):
        filename_column = str(msf_profile.get("filename_column") or "").strip()

    filename_value = ""
    if filename_column and hasattr(row, "index") and filename_column in row.index:
        filename_value = str(row.get(filename_column) or "").strip()
    elif hasattr(row, "index") and "filename" in row.index:
        filename_value = str(row.get("filename") or "").strip()

    if filename_value:
        base_name = os.path.basename(filename_value)
        stem = os.path.splitext(base_name)[0]
        if stem:
            return stem
    return "Untitled"


def build_pipeline_aligned_lod_metadata(
    *,
    msf_service: Any,
    row: Any,
    zenodo_record: Dict[str, Any],
    mapping_config: Dict[str, Any],
    msf_profile: Dict[str, Any],
    zenodo_mapping: Dict[str, Any] | None = None,
    session_id: int | None = None,
    with_provenance: bool = False,
    standard: str | None = None,
    expected_modality: str | None = None,
) -> Dict[str, Any] | tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Apply repository mappings and normalize them before mapping the selected LOD format.
    Only non-empty mapped values replace metadata already supplied for the source.
    """
    zenodo_metadata = {}
    if isinstance(zenodo_record, dict):
        candidate = zenodo_record.get("metadata")
        if isinstance(candidate, dict):
            zenodo_metadata = dict(candidate)

    provenance = {key: {'source': 'entered'} for key, value in zenodo_metadata.items() if has_non_empty_value(value)}
    item_defaults = {}
    source_name = str(row.get((msf_profile or {}).get('filename_column') or 'filename', '') or '').strip().replace('\\', '/')
    if session_id is not None:
        from database.models import BatchFileMetadata
        from services.lod_reliability import MetadataRows
        from services.submission_pipeline_service import _split_batch_shared_zenodo_metadata
        entries = BatchFileMetadata.query.filter_by(session_id=session_id).all()
        rows = MetadataRows([(entry.filename, json.loads(entry.metadata_json)) for entry in entries], [entry.filename for entry in entries])
        shared, item_defaults = _split_batch_shared_zenodo_metadata(zenodo_metadata)
        batch_metadata = rows.get(source_name) or {}
        zenodo_metadata = merge_non_empty_metadata(shared, batch_metadata)
        provenance = {key: {'source': 'batch' if has_non_empty_value(batch_metadata.get(key)) else 'shared'}
                      for key, value in zenodo_metadata.items() if has_non_empty_value(value)}
        zenodo_record = {**zenodo_record, 'metadata': zenodo_metadata}

    if standard:
        from services.submission_pipeline_service import _extract_standard_mapping, _infer_lod_modality

        modality = _infer_lod_modality(source_name, zenodo_metadata)
        if expected_modality is not None and expected_modality != modality:
            raise ValueError(f'The selected source uses the {modality.upper()} mapping. Choose its modality and try again.')
        mapping_config = _extract_standard_mapping(mapping_config, standard, modality)
        zenodo_mapping = _extract_standard_mapping(zenodo_mapping, 'zenodo', modality)
        if standard == 'zenodo':
            zenodo_mapping = mapping_config
            mapping_config = {}

    zenodo_metadata = _apply_sample_mapping(
        msf_service, row, {'metadata': zenodo_metadata}, zenodo_mapping,
        provenance if with_provenance else None,
    )

    fallback_title = infer_row_fallback_title(row, msf_profile)
    fallback_options = {}
    if session_id is not None:
        from services.submission_pipeline_service import _derive_batch_fallback_title, _derive_batch_fallback_creators, NEUTRAL_ITEM_DESCRIPTION
        fallback_title = _derive_batch_fallback_title(zenodo_metadata, source_name)
        fallback_options = {'fallback_description': NEUTRAL_ITEM_DESCRIPTION,
                            'fallback_creators': _derive_batch_fallback_creators(zenodo_metadata, item_defaults)}
    normalized_base = normalize_zenodo_metadata(
        zenodo_metadata,
        apply_defaults=True,
        fallback_title=fallback_title,
        **fallback_options,
    )
    # Keep LOD-only settings (such as the provider) which the Zenodo normalizer
    # intentionally excludes from API metadata, just as submission does.
    normalized_base = merge_non_empty_metadata(zenodo_metadata, normalized_base)
    for key in normalized_base:
        if key not in provenance:
            provenance[key] = {'source': 'inferred' if key == 'title' else 'default'}
    access_error = explicit_zenodo_access_error(zenodo_metadata)
    if access_error:
        normalized_base['access_right'] = zenodo_metadata['access_right']
        provenance['access_right']['error'] = access_error
        if provenance.get('license', {}).get('source') == 'default':
            normalized_base.pop('license', None)
            provenance.pop('license', None)
    metadata = _apply_sample_mapping(
        msf_service, row, {**zenodo_record, 'metadata': normalized_base}, mapping_config,
        provenance if with_provenance else None,
    )
    return (metadata, provenance) if with_provenance else metadata


def _apply_sample_mapping(msf_service, row, record, mapping, provenance):
    base = record['metadata']
    if not mapping:
        return base
    result = msf_service.apply_lod_mapping(row, record, mapping, include_defaults=False)
    if provenance is not None:
        incoming = dict(provenance)
        for tag, item in mapping.items():
            values = msf_service.apply_lod_mapping(row, record, {tag: item}, include_defaults=False)
            for key, value in values.items():
                if has_non_empty_value(value):
                    field = item.get('field') or ''
                    origin = incoming.get(field.removeprefix('metadata.'), {}) if item.get('source') == 'zenodo' else {}
                    source = origin.get('source')
                    if source not in ('default', 'inferred'):
                        source = 'mapped' if item.get('source') in ('msf', 'zenodo') else 'entered'
                    provenance[key] = {'source': source, 'field': field or 'Static value'}
    return merge_non_empty_metadata(base, result)


def add_sample_rights_messages(validation, metadata, provenance):
    """Keep local checks separate from the evidence behind the access and license values."""
    access_origin = provenance.get('access_right', {})
    if access_origin.get('error'):
        validation['valid'] = False
        validation['status'] = 'invalid'
        validation.setdefault('errors', []).append(access_origin['error'])
    if access_origin.get('source') == 'default':
        validation.setdefault('warnings', []).append('The access value is a default. Confirm the intended access before depositing.')
    if metadata.get('license') and provenance.get('license', {}).get('source') == 'default':
        validation.setdefault('warnings', []).append('The license is a default. Verify which license applies to this source before depositing or sharing the metadata.')
    return validation


def record_for_metadata_row(row, profile, record):
    """Preview the selected source's modality instead of a fixed example model."""
    column = (profile or {}).get('filename_column') or 'filename'
    value = str(row.get(column, '') or '').strip().replace('\\', '/')
    if not value or value.lower() == 'nan':
        raise ValueError('The selected metadata row needs a source filename')
    name = os.path.basename(value)
    from services.edm_service import EdmService
    record = dict(record or {})
    files = EdmService()._normalize_zenodo_files(record)
    if not any((file.get('key') or file.get('filename')) == name for file in files):
        files = [{'key': name, 'filename': name}]
    record['files'] = files
    return record, name


def spreadsheet_samples(df, profile, service):
    """Name every source row and summarize input gaps; this does not validate exports."""
    from services.edm_service import EdmService
    from services.submission_pipeline_service import _infer_lod_modality

    filename_column = profile.get('filename_column') or 'filename'
    mapping = service.suggest_column_mapping(list(df.columns))
    content_types = EdmService().get_file_content_types()
    aliases = {'_creators_raw': 'creators', '_filename': 'filename'}
    columns = {aliases.get(target, target): column for column, target in mapping.items()}
    samples, missing = [], {'filename': 0, 'title': 0, 'description': 0, 'creators': 0}
    names = {}
    def text(value):
        value = str(value).strip() if value is not None else ''
        return '' if value.lower() in ('nan', 'none', '<na>') else value
    for index, (_, row) in enumerate(df.iterrows()):
        name = text(row.get(filename_column))
        title = text(row.get(columns.get('title', 'title')))
        samples.append({'row_index': index, 'filename': name, 'title': title,
                        'modality': _infer_lod_modality(name, {}, content_types=content_types) if name else None,
                        'label': f"{name or 'Missing filename'} · row {index + 1}"})
        if name:
            names[name.casefold()] = names.get(name.casefold(), 0) + 1
        for key in missing:
            column = filename_column if key == 'filename' else columns.get(key, columns.get('creator', 'creator') if key == 'creators' else key)
            if not text(row.get(column)):
                missing[key] += 1
    return {'sample_records': samples, 'quality_summary': {'row_count': len(df), 'missing': missing,
            'duplicate_source_count': sum(count - 1 for count in names.values() if count > 1),
            'scope': 'Spreadsheet values before defaults; export validation applies only to the selected preview.'}}
