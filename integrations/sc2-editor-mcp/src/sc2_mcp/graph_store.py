"""Rebuildable SC2 resource indexes. Never store game payloads in SQLite."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import uuid
from contextlib import contextmanager, closing

from .agent_bridge import WORKSPACE, process_lock, runtime_base
from .casc import _check_cancel, _progress
from .errors import SC2Error
from sc2_casc import BUNDLED_DLL, BUNDLED_SHA256, CascProcess
from sc2_official import identity
from sc2_catalog_inputs import logical_asset as logical


class ManagedReader:
    """Exact local reads only. Never treat an unavailable enumeration as empty."""
    def __init__(self,install):
        self.install=install
        self.pending={}

    def prefetch(self,names):
        from .casc import extract_casc
        names=list(dict.fromkeys(name for name in names if name not in self.pending))
        if not names:
            return
        with tempfile.TemporaryDirectory(prefix='sc2graph-') as temp:
            output=Path(temp)/'assets'
            result=extract_casc(self.install,names,output)
            paths={row['path'].casefold():row for row in result['files']}
            for name in names:
                row=paths[name.replace('\\','/').casefold()]
                data=(output/row['path']).read_bytes()
                if hashlib.sha256(data).hexdigest()!=row['sha256']:
                    raise SC2Error('CASC_OUTPUT_INVALID','CASC content changed after verification')
                self.pending[name]=data

    def read(self,name):
        self.prefetch([name])
        return self.pending.pop(name)

    def asset_batches(self):
        raise SC2Error('graph_casc_unavailable',
                       'Exact reads available. Native CASC enumeration required for a rebuild. '
                       + getattr(self, 'native_error', ''))


@contextmanager
def native_reader(install):
    if hashlib.sha256(BUNDLED_DLL.read_bytes()).hexdigest()!=BUNDLED_SHA256:
        raise SC2Error('dll_identity','CascLib checksum mismatch')
    import sc2_casc
    candidates = [sys.executable,getattr(sys,'_base_executable',None)]
    failures=[]
    for exe in dict.fromkeys(candidates):
        if not exe or not Path(exe).is_file():
            continue
        try:
            child=CascProcess(BUNDLED_DLL,install,_command=[
                exe,'-B',str(Path(sc2_casc.__file__).resolve()),str(BUNDLED_DLL),str(install),'ansi'])
        except (OSError,ValueError) as exc:
            failures.append(str(exc))
            continue
        with child:
            yield child
        return
    if failures and all(reason.partition(';')[0].strip()=='CascOpenStorage (ansi) failed: 2'
                        for reason in failures):
        if os.name == 'nt' and (Path(install)/'.build.info').is_file():
            with tempfile.TemporaryDirectory(prefix='sc2graph-casc-') as view:
                try:
                    child = CascProcess(BUNDLED_DLL, install, _command=[
                        sys.executable, '-B', str(Path(sc2_casc.__file__).resolve()),
                        str(BUNDLED_DLL), str(install), 'ansi', view])
                except (OSError, ValueError) as exc:
                    failures.append(str(exc))
                else:
                    with child:
                        yield child
                    return
        reader = ManagedReader(install)
        reader.native_error = failures[-1]
        yield reader
        return
    raise SC2Error('graph_casc_unavailable','; '.join(failures))

VERSION = 1
TYPES = {ext: kind for kind, group in {
    'model':'m3', 'animation':'m3a fxe fxa', 'texture':'dds tga png jpg',
    'audio':'wav ogg mp3', 'video':'ogv webm', 'ui':'sc2layout sc2style',
}.items() for ext in group.split()}


def provider(path, size, key, locale_flags, component=None, origin='official'):
    path = path.replace('\\','/')
    low = path.casefold()
    rel = logical(path)
    ext = rel.rpartition('.')[2]
    prefix = low[:-len(rel)].rstrip('/')
    container = prefix.rsplit('/',1)[-1]
    locale = container.split('.')[0] if container else 'base'
    return (rel, rel.rsplit('/',1)[-1], ext, TYPES.get(ext,'unknown'),
            component or prefix.rpartition('/')[0], locale, path, size, key, locale_flags, origin)


def connect(path):
    db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    return db


def meta(path, table='manifest'):
    if not path.exists():
        return {}
    with closing(connect(path)) as db:
        if table not in ('manifest','symbol_manifest'):
            raise ValueError(table)
        if not db.execute("select 1 from sqlite_master where type='table' and name=?", (table,)).fetchone():
            return {}
        return json.loads(db.execute(f'select value from {table}').fetchone()[0])


@contextmanager
def publish(path, info, cancel):
    path.parent.mkdir(parents=True,exist_ok=True)
    with process_lock(path.with_suffix('.lock')):
        tmp = path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
        try:
            with closing(sqlite3.connect(tmp)) as db:
                db.executescript("""
                    -- The MCP host can write the index but not SQLite's OS sort directory.
                    PRAGMA temp_store=MEMORY;
                    CREATE TABLE manifest(value TEXT);
                    CREATE TABLE assets(logical_path TEXT, filename TEXT, extension TEXT,
                        kind TEXT, component TEXT, locale TEXT, virtual_path TEXT,
                        size INTEGER, content_key TEXT, locale_flags INTEGER, origin TEXT);
                """)
                yield db
                _check_cancel(cancel)
                for col in ('logical_path','filename','component','kind','content_key'):
                    db.execute(f'create index idx_{col} on assets({col})')
                info = dict(info, count=db.execute('select count(*) from assets').fetchone()[0],
                            version=VERSION, generation=uuid.uuid4().hex)
                db.execute('insert into manifest values(?)',(json.dumps(info),))
                db.commit()
                if db.execute('pragma quick_check').fetchone()[0]!='ok':
                    raise ValueError('Invalid graph database')
            _check_cancel(cancel)
            if path.name == 'catalog.sqlite':
                from .graph_project import install_inventory
                install_inventory(path, tmp, cancel)
            else:
                os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)


INSERT = 'insert into assets values(?,?,?,?,?,?,?,?,?,?,?)'


def official_path(info):
    base = runtime_base() if os.environ.get('SC2_AGENT_RUNTIME_ROOT') else WORKSPACE.with_name(WORKSPACE.name+'-data')
    return base/'reference'/'sc2graph'/info['install_id']/info['build_key']/'assets.sqlite'


def official(install, cancel=None, force=False):
    info = identity(install)
    path = official_path(info)
    if hashlib.sha256(BUNDLED_DLL.read_bytes()).hexdigest()!=BUNDLED_SHA256:
        raise SC2Error('dll_identity','CascLib checksum mismatch')
    if not force:
        old = meta(path)
        if old.get('identity')==info and old.get('version')==VERSION and old.get('dll')==BUNDLED_SHA256:
            return path
    with publish(path,dict(identity=info,dll=BUNDLED_SHA256),cancel) as db:
        with native_reader(install) as reader:
            count = 0
            for batch in reader.asset_batches():
                _check_cancel(cancel)
                db.executemany(INSERT,(provider(*row) for row in batch))
                count += len(batch)
                if count % 32768 == 0:
                    _progress(cancel,min(65,5+count//10000),f'CASC {count}')
        if not count or identity(install)!=info:
            raise SC2Error('graph_changed','Empty inventory or installation changed')
    return path
