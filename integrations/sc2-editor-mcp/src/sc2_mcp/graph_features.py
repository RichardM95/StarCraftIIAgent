"""Offline visual and language retrieval. All model input is local numeric data."""
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

from .errors import SC2Error
from .graph_inspect import TERMS
from .graph_store import logical


def features(image):
    import numpy as np
    thumb=image.convert('RGBA').resize((32,32))
    p=np.asarray(thumb,dtype=float)/255
    visible=p[:,:,3]>.2
    rgb=p[:,:,:3][visible]
    colors=Counter()
    if len(rgb):
        for r,g,b in rgb:
            if max(r,g,b)-min(r,g,b)<.16:
                name='黑色' if max(r,g,b)<.24 else '白色' if min(r,g,b)>.75 else '灰色'
            elif r>g*1.3 and b>g*1.3 and min(r,b)>.43*max(r,b):
                name='紫色'
            elif r>b*1.5 and g>b*1.5 and min(r,g)>.57*max(r,g):
                name='黄色'
            else:
                name=('红色','绿色','蓝色')[int(np.argmax([r,g,b]))]
            colors[name]+=1
    hist=np.histogramdd(rgb,bins=4,range=((0,1),)*3)[0].reshape(-1)
    hist/=max(1,hist.sum())
    gray=thumb.convert('L').resize((9,8))
    dhash=sum((gray.getpixel((x,y))>gray.getpixel((x+1,y)))<<(8*y+x)
              for y in range(8) for x in range(8))
    tags=[c for c,n in colors.most_common(3) if n>=len(rgb)*.12]
    return dict(tags=tags,alpha_fraction=round(1-visible.mean(),4),dhash=f'{dhash:016x}',
                histogram=hist.round(5).tolist())


def vector_model():
    import numpy as np
    raw=os.environ.get('SC2_GRAPH_MODEL')
    if not raw:
        return None
    path=Path(raw)
    if not path.is_absolute() or not path.is_file() or path.stat().st_size>128*1024**2:
        raise SC2Error('graph_model_invalid','Expected local JSON embedding model up to 128 MiB')
    data=path.read_bytes()
    model=json.loads(data)
    terms=model['tokens']
    vectors=np.asarray(model['vectors'],dtype=float)
    if (vectors.ndim!=2 or len(terms)!=len(vectors) or not 1<=vectors.shape[1]<=4096
            or not np.isfinite(vectors).all() or not all(isinstance(t,str) and t for t in terms)):
        raise SC2Error('graph_model_invalid','Invalid vocabulary or vector matrix')
    matrix=np.asarray(model.get('color_projection',[]),dtype=float)
    if matrix.size and (matrix.shape!=(64,vectors.shape[1]) or not np.isfinite(matrix).all()):
        raise SC2Error('graph_model_invalid','Color projection must be 64 by embedding dimension')
    vocab={t.casefold():v for t,v in zip(terms,vectors)}
    def embed(text,hist=None):
        chunks=re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+',text.casefold())
        tokens={term for chunk in chunks for term in (chunk,*[chunk[i:i+n] for n in (2,3,4) for i in range(len(chunk)-n+1) if not chunk.isascii()])}
        vals=[vocab[t] for t in sorted(tokens) if t in vocab]
        out=np.mean(vals,axis=0) if vals else np.zeros(vectors.shape[1])
        if hist and matrix.size:
            out+=np.asarray(hist)@matrix
        return out/max(1e-12,np.linalg.norm(out))
    return hashlib.sha256(data).hexdigest(),embed


def record(path,row,feature):
    with closing(sqlite3.connect(path,timeout=15)) as db:
        db.execute('create table if not exists visual(component,path,identity,data,primary key(component,path))')
        db.execute('insert or replace into visual values(?,?,?,?)',
                   (row['component'],row['virtual_path'],stamp(row),json.dumps(feature)))
        db.commit()


def stamp(row):
    return json.dumps([row['size'],row.get('content_key'),row.get('index_id')])


def vector_scores(path,model,rows,values,query):
    """One offline cache shard per model. Paths and feature content bind every vector."""
    import numpy as np
    revision,embed=model
    cache=path.with_name('vectors-'+revision+'.sqlite')
    vector=embed(query)
    scores={}
    with closing(sqlite3.connect(cache,timeout=30)) as db:
        db.execute('create table if not exists vectors(id text primary key, data blob)')
        for k,row in rows.items():
            features=values.get(k,{})
            text=row['filename']+' '+' '.join(features.get('tags',[]))
            hist=features.get('histogram')
            key=hashlib.sha256(json.dumps([text,hist]).encode()).hexdigest()
            old=db.execute('select data from vectors where id=?',(key,)).fetchone()
            if old and len(old[0])==len(vector)*4:
                embedding=np.frombuffer(old[0],dtype='<f4')
            else:
                embedding=embed(text,hist).astype('<f4')
                db.execute('insert or replace into vectors values(?,?)',(key,embedding.tobytes()))
            scores[k]=float(vector@embedding)
        db.commit()
    return scores


def nearest(path,rows,query,limit,offset,visual=False):
    import numpy as np
    model=None if visual else vector_model()
    by_id={(r['component'],r['virtual_path']):r for r in rows}
    values={}
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            for comp,file,key,data in db.execute('select * from visual'):
                row=by_id.get((comp,file))
                if row and key==stamp(row):
                    values[comp,file]=json.loads(data)
    target=logical(query.removeprefix('asset:'))
    if visual:
        matches=[values[k] for k,r in by_id.items() if r['logical_path']==target and k in values]
        if len(matches)!=1:
            raise SC2Error('graph_visual_target','Analyze one unique texture provider first')
        source=matches[0]
    vector=vector_scores(path,model,by_id,values,query) if model else {}
    ranked=[]
    for k,row in by_id.items():
        item=values.get(k,{})
        score=0
        if visual:
            if not item or row['logical_path']==target:
                continue
            diff=(int(item['dhash'],16)^int(source['dhash'],16)).bit_count()/64
            color=np.abs(np.array(item['histogram'])-source['histogram']).sum()/2
            score=1-.5*diff-.5*color
        else:
            words=[v for term,v in TERMS.items() if term in query]
            tags=item.get('tags',[])
            score=sum(t in query for t in tags)*.6+sum(w in row['filename'] for w in words)*.4
            if query.casefold() in row['filename']:
                score+=1
            if model:
                score+=vector[k]
        if score>0:
            ranked.append(dict(row,score=round(score,5),inferred_tags=item.get('tags',[])))
    ranked.sort(key=lambda x:(-x['score'],x['virtual_path']))
    return dict(items=ranked[offset:offset+limit],total=len(ranked),truncated=offset+limit<len(ranked),
                analyzed=len(values),model_sha256=model[0] if model else None,
                coverage='visual_features' if visual else 'local_embeddings' if model else 'local_terms_and_colors')
