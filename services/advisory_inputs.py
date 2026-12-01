"""Read the selected session worksheet under a site-owned mapping contract."""
from collections import Counter, defaultdict
from contextlib import contextmanager, closing
import csv
from dataclasses import dataclass, field
import hashlib
import json
from io import BytesIO, TextIOWrapper
import os
from pathlib import Path, PureWindowsPath
import re
from stat import S_ISDIR, S_ISLNK, S_ISREG
from zipfile import ZipFile

from flask import current_app
import pandas as pd

from exceptions import ValidationError
from services.msf_service import MSFService

PROFILES = ("edm", "crm", "mods", "zenodo")
MAX_INPUT = 32 * 1024**2
MAX_ROWS = 10000
MAX_COLUMNS = 512
MAX_CELLS = 1_000_000
MAX_CSV_LINE = 1024**2
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _unique_registry_keys(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate key in the operator registry.")
    return values


def contracts():
    from services.advisory_inference import MAX_FIELDS, SUPPORTED_TARGETS
    from services.advisory_mapping import validate_sources
    registry = {"unbound": {"label": "Unregistered worksheet", "sources": []}}
    filename = current_app.config.get("ADVISORY_CONTRACTS_FILE")
    if filename:
        try:
            configured = json.loads(Path(filename).read_text(encoding="utf-8"), object_pairs_hook=_unique_registry_keys)
            if not isinstance(configured, dict) or "unbound" in configured:
                raise ValueError()
            for key, entry in configured.items():
                if not KEY.fullmatch(key) or not isinstance(entry, dict) or not {"label", "sources"} <= entry.keys() <= {"label", "sources", "model_columns", "model_target_columns"}:
                    raise ValueError()
                if not isinstance(entry["label"], str) or not 1 <= len(entry["label"]) <= 120:
                    raise ValueError()
                validate_sources(entry["sources"])
                if "model_columns" in entry:
                    columns = entry["model_columns"]
                    if (not isinstance(columns, list) or len(columns) > MAX_FIELDS
                            or any(not isinstance(c, str) or not c.strip() or len(c) > 160 for c in columns)
                            or len(set(columns)) != len(columns)):
                        raise ValueError("Invalid source column list for model use.")
                if "model_target_columns" in entry:
                    restrictions = entry["model_target_columns"]
                    roles = {f"{profile}.{name}" for profile, names in SUPPORTED_TARGETS.items() for name in names}
                    if ("model_columns" not in entry or not isinstance(restrictions, dict)
                            or restrictions.keys() - roles):
                        raise ValueError("Invalid target role for model column restrictions.")
                    for labels in restrictions.values():
                        if (not isinstance(labels, list) or any(label not in entry["model_columns"] for label in labels)
                                or len(labels) != len(set(labels))):
                            raise ValueError("Target restrictions must select distinct approved model columns.")
                registry[key] = entry
        except (OSError, ValueError, TypeError) as exc:
            raise ValidationError("The site's advisory import contracts could not be loaded.") from exc
    return registry


@dataclass
class Source:
    path: Path
    options: dict
    filename_column: str | None
    content: bytes
    sha256: str
    scope: tuple = ()

    def fingerprint(self, contract, profiles, model):
        from services.advisory_mapping import PROFILE_VERSION
        from services.advisory_inference import MODELS
        return digest({"schema": 2, "source_scope": self.scope, "versions": {p: PROFILE_VERSION[p] for p in profiles},
                       "model_sha256": MODELS.get(model), "msf": self.sha256, "parse": self.options, "filename": self.filename_column,
                       "contract": contract, "profiles": profiles, "model": model})


def mounted_root(session, actor, profile):
    from services.session_access_service import MOUNTED_INPUT_ORIGIN, can_use_mounted_inputs
    if not can_use_mounted_inputs(actor):
        return None
    if session.origin_type != MOUNTED_INPUT_ORIGIN and profile.get("storage_mode") != "local":
        return None
    configured = current_app.config.get("LOCAL_INPUT_PATH")
    directory = profile.get("directory_root")
    if configured and isinstance(directory, str) and directory:
        try:
            root = Path(directory).resolve()
            if root.is_relative_to(Path(configured).resolve()) and root.is_dir():
                return root
        except (OSError, RuntimeError) as exc:
            raise ValidationError("The selected mounted directory is unreadable.") from exc
    return None


def _session_roots(session):
    paths = [session.session_dir]
    if session.hdpc_path:
        paths.append(str(Path(session.hdpc_path).parent))
    # A legacy bare HDPC filename has no session-directory component.
    try:
        roots = {Path(p).resolve() for p in paths if p and Path(p).name not in ("", ".", "..")}
    except (OSError, RuntimeError) as exc:
        raise ValidationError("The session storage location could not be resolved.") from exc
    return {root for root in roots if root != Path.cwd() and root != root.parent}


@contextmanager
def _read_regular(path):
    # Open a resolved path component by component. A replacement symlink cannot redirect a read.
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open(path.anchor, flags | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=directory)
        if not S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise ValidationError("The selected source must be a regular file.")
        with os.fdopen(fd, "rb") as stream:
            yield stream
    finally:
        os.close(directory)


def _revision(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def session_source(session, actor):
    from routes.msf_routes import _get_session_msf_profile
    profile = _get_session_msf_profile(session.id)
    roots = _session_roots(session)
    mounted = mounted_root(session, actor, profile)
    path = profile.get("file_path")
    if not path:
        uploads = [root / "uploads" for root in roots]
        candidates = {p.resolve() for directory in uploads if directory.is_dir() for p in directory.iterdir()
                      if p.suffix.lower() in (".csv", ".xlsx", ".xls") and p.is_file()}
        if len(candidates) != 1:
            raise ValidationError("Select one session MSF before starting advisory mapping.")
        path = candidates.pop()
    else:
        if not isinstance(path, str):
            raise ValidationError("The stored worksheet path is invalid.")
        if mounted:
            # A mounted session may select a worksheet separately from its asset directory.
            roots.add(Path(current_app.config["LOCAL_INPUT_PATH"]).resolve())
    try:
        path = Path(path).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValidationError("The selected worksheet is no longer readable.") from exc
    if not any(path.is_relative_to(root) for root in roots):
        raise ValidationError("The selected MSF must be a session file or an authorized mounted input.")
    if path.suffix.lower() not in (".csv", ".xlsx", ".xls"):
        raise ValidationError("Choose a CSV or Excel metadata source file.")
    try:
        with _read_regular(path) as stream:
            initial = _revision(os.fstat(stream.fileno()))
            content = stream.read(MAX_INPUT + 1)
            if _revision(os.fstat(stream.fileno())) != initial:
                raise ValidationError("The worksheet changed while its revision was being read.")
    except OSError as exc:
        raise ValidationError("The selected worksheet is no longer readable.") from exc
    if len(content) > MAX_INPUT:
        raise ValidationError("The advisory worksheet exceeds 32 MiB.")
    scope = (session.id, str(path), str(mounted) if mounted else None,
             tuple(sorted(str(p) for p in _session_roots(session))))
    return Source(path, profile.get("parse_options") or {}, profile.get("filename_column"),
                  content, hashlib.sha256(content).hexdigest(), scope)


def _dimensions(height, width):
    if height > MAX_ROWS + 1 or width > MAX_COLUMNS or height * width > MAX_CELLS:
        raise ValidationError("Advisory worksheets allow 10,000 data rows, 512 columns and one million cells.")


def _table(records, *, excel=False):
    headers = None
    rows = []
    for number, row in enumerate(records, 1):
        _dimensions(number, len(row))
        if headers is not None:
            _dimensions(number, len(headers))
        if not any(value.strip() for value in row):
            continue
        if headers is None:
            headers = list(row)
            if not all(v.strip() for v in headers) or len({v.strip().casefold() for v in headers}) != len(headers):
                raise ValidationError("Source headers must be nonempty and unique, including case and surrounding spaces.")
        else:
            if excel and len(row) < len(headers):
                row.extend([""] * (len(headers) - len(row)))
            if len(row) != len(headers):
                raise ValidationError("Data rows must match the source header width.")
            rows.append(row)
    if not headers or not rows:
        raise ValidationError("The selected worksheet requires a header and at least one data row.")
    return headers, rows


def _csv_table(source, options):
    with TextIOWrapper(BytesIO(source.content), encoding="utf-8-sig", newline="") as stream:
        delimiter = options.get("delimiter")
        if not delimiter:
            sample = stream.read(65536)
            stream.seek(0)
            try:
                delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
            except csv.Error:
                first = next((line for line in sample.splitlines() if line.strip()), "")
                delimiter = max(",;\t|", key=first.count)
        if not isinstance(delimiter, str) or len(delimiter) != 1:
            raise ValidationError("The CSV delimiter must be one character.")

        def lines():
            while line := stream.readline(MAX_CSV_LINE + 1):
                if len(line) > MAX_CSV_LINE:
                    raise ValidationError("A physical CSV line exceeds one million characters.")
                yield line

        headers, rows = _table(csv.reader(lines(), delimiter=delimiter, strict=True))
    explicit = options.get("use_first_row_as_header")
    if explicit is None:
        # Preserve the workflow's headerless detection using the bounded prefix it actually inspects.
        first = pd.DataFrame([headers])
        headerless = MSFService()._is_headerless_csv(pd.DataFrame(columns=headers), first)
    else:
        headerless = not explicit
    if headerless:
        raise ValidationError("Advisory mapping requires a worksheet with explicit source headers.")
    return headers, rows


def _sheet_name(names, options):
    selected = options.get("sheet_name")
    if selected and selected in names:
        return selected
    if len(names) == 1 and not selected:
        return names[0]
    raise ValidationError("Select the source worksheet by name in the MSF settings.")


def _excel_table(source, options):
    if source.path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook
        with ZipFile(BytesIO(source.content)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 128 * 1024**2:
                raise ValidationError("The expanded advisory workbook exceeds 128 MiB.")
        with closing(load_workbook(BytesIO(source.content), read_only=True, data_only=True, keep_links=False)) as book:
            sheet = book[_sheet_name(book.sheetnames, options)]
            _dimensions(sheet.max_row or 0, sheet.max_column or 0)
            # Some exporters understate the declared dimensions. Check actual row widths too.
            sheet.reset_dimensions()
            return _table((["" if v is None else str(v) for v in row]
                           for row in sheet.iter_rows(values_only=True)), excel=True)
    import xlrd
    book = xlrd.open_workbook(file_contents=source.content, on_demand=True, ragged_rows=True)
    try:
        sheet = book.sheet_by_name(_sheet_name(book.sheet_names(), options))
        _dimensions(sheet.nrows, sheet.ncols)

        def rows():
            for n in range(sheet.nrows):
                values = []
                for cell in sheet.row(n):
                    value = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        value = xlrd.xldate_as_datetime(value, book.datemode)
                    elif cell.ctype == xlrd.XL_CELL_NUMBER and value.is_integer():
                        value = int(value)
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        value = bool(value)
                    elif cell.ctype == xlrd.XL_CELL_ERROR:
                        value = ""
                    values.append(str(value))
                yield values
        return _table(rows(), excel=True)
    finally:
        book.release_resources()


def worksheet(source):
    try:
        if not isinstance(source.options, dict):
            raise ValidationError("The worksheet parse options are invalid.")
        options = MSFService()._normalize_parse_options(source.options)
        if source.path.suffix.lower() == ".csv":
            headers, rows = _csv_table(source, options)
        else:
            headers, rows = _excel_table(source, options)
    except ValidationError:
        raise
    except Exception as exc:
        # Keep malformed workbook and parser errors from leaving a durable run stuck in the queue.
        raise ValidationError("The selected worksheet could not be decoded.") from exc
    filename = source.filename_column
    if filename is None:
        filename = next((header for header in headers if header.casefold() == "filename"), None)
    if filename is not None and filename not in headers:
        raise ValidationError("The stored filename column does not exactly match the worksheet.")
    index = headers.index(filename) if filename else None
    paths = [row[index].replace("\\", "/") if index is not None else "" for row in rows]
    duplicates = {name for name, count in Counter(paths).items() if name and count > 1}
    return headers, rows, paths, duplicates, index is not None


def _asset_directory(path):
    try:
        resolved = path.resolve(strict=True)
        st = resolved.stat()
        if S_ISDIR(st.st_mode):
            return resolved, _revision(st)
    except (OSError, RuntimeError):
        pass
    return None


@dataclass
class AssetIndex:
    entries: dict
    conflicts: set
    scope: tuple
    directories: dict
    read_revisions: dict = field(default_factory=dict)

    def current(self):
        return all(_asset_directory(parent) == state for parent, state in self.directories.items())

    def content_unchanged(self, name):
        try:
            path, _ = self.entries[name]
            with _read_regular(path) as stream:
                return self.read_revisions[name] == _revision(os.fstat(stream.fileno()))
        except (KeyError, OSError, ValidationError):
            return False

    def reference(self, name, *, verify_content=True):
        if name in self.conflicts:
            raise ValidationError("Several rows claim the same source asset.")
        if name not in self.entries:
            raise ValidationError("The row needs one matching regular asset at its exact relative path.")
        path, identity = self.entries[name]
        # Small trees can reject a stale snapshot before opening the file. A hashed
        # result also checks the entire directory namespace after the read.
        if len(self.directories) <= 16 and not self.current():
            raise ValidationError("The session asset paths changed since indexing.")
        try:
            with _read_regular(path) as stream:
                before = os.fstat(stream.fileno())
                if (before.st_dev, before.st_ino) != identity:
                    raise ValidationError("The selected asset changed after path resolution.")
                fingerprint = hashlib.file_digest(stream, "sha256").hexdigest() if verify_content else None
                if _revision(before) != _revision(os.fstat(stream.fileno())):
                    raise ValidationError("The selected asset changed while its bytes were being read.")
        except OSError as exc:
            raise ValidationError("The selected asset is no longer readable.") from exc
        if verify_content and not self.current():
            raise ValidationError("The session asset paths changed while the file was being read.")
        result = {"relative_path": name, "location_sha256": digest(str(path))}
        if fingerprint is None:
            result["content_status"] = "located_unhashed"
        else:
            result["sha256"] = fingerprint
            self.read_revisions[name] = _revision(before)
        return result


def asset_index(session, actor, paths, *, previous=None):
    from database.models import File
    from routes.msf_routes import _get_session_msf_profile
    roots = _session_roots(session)
    mounted = mounted_root(session, actor, _get_session_msf_profile(session.id))
    authorized = roots | ({mounted} if mounted else set())
    count = Counter(paths)
    names = [name for name in count if name and not PureWindowsPath(name).drive
             and not Path(name).is_absolute() and ".." not in Path(name).parts and "\x00" not in name]
    registered = defaultdict(set)
    # Restrict queries to this worksheet; SQLite also accepts these batch sizes.
    for offset in range(0, len(names), 400):
        records = File.query.with_entities(File.filename, File.path).filter(
            File.session_id == session.id, File.filename.in_(names[offset:offset + 400]))
        for name, path in records:
            if path:
                registered[name].add(Path(path))
    scope = (frozenset(roots), mounted, frozenset(count.items()),
             frozenset((name, path) for name, candidates in registered.items() for path in candidates))
    if previous is not None and previous.scope == scope and previous.current():
        return previous

    directories = {}

    def inspect(candidate):
        # Record each directory whose entries decide the lookup, including symlink
        # targets and missing candidate parents. Verify the aggregate snapshot on reuse.
        seen = set()
        while True:
            parent = candidate.parent
            if parent not in directories:
                directories[parent] = _asset_directory(parent)
            info = directories[parent]
            if info is None:
                raise FileNotFoundError
            path = info[0] / candidate.name
            st = path.lstat()
            if not S_ISLNK(st.st_mode):
                return path, st
            if path in seen or len(seen) >= 40:
                raise OSError("Unresolvable asset link")
            seen.add(path)
            candidate = path.parent / path.readlink()

    entries, claims = {}, defaultdict(list)
    for name in names:
        candidates = {(root / "uploads" / name) for root in roots} | registered[name]
        if mounted:
            candidates.add(mounted / name)
        matches = {}
        for candidate in candidates:
            try:
                path, stat = inspect(candidate)
                if not any(path.is_relative_to(root) for root in authorized):
                    continue
                if S_ISREG(stat.st_mode):
                    matches[path] = (stat.st_dev, stat.st_ino)
            except (OSError, RuntimeError):
                continue
        if len(matches) == 1:
            entries[name] = next(iter(matches.items()))
        # Even an ambiguous row can compete with another row for one of its possible files.
        for identity in set(matches.values()):
            claims[identity].append(name)
    conflicts = {name for name in names if count[name] > 1}
    for alternatives in claims.values():
        if len(alternatives) > 1:
            conflicts.update(alternatives)
    return AssetIndex(entries, conflicts, scope, directories)


def confirm_asset_reference(session, actor, paths, index, name, reference):
    """Check all worksheet aliases and the selected bytes before releasing a ready result."""
    current = asset_index(session, actor, paths, previous=index)
    if current is index and current.content_unchanged(name):
        return current
    if current.reference(name) != reference:
        raise ValidationError("The selected source asset changed during catalogue verification.")
    return current
