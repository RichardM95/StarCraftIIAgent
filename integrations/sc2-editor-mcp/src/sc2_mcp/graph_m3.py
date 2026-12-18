"""SC2Graph MD34 material slots, composite links and sequence sampling."""
import struct

# The slot order belongs to MODL, not to the order of entries in the index.
FAMILIES = {1:('MAT_', {15:268,16:280,17:280,18:280,19:340,20:352}),
            2:('DIS_', {4:68}),3:('CMP_', {2:28}),5:('VOL_', {0:84})}
LAYERS = 'diffuse decal specular gloss emissive emissive2 environment environment_mask alpha alpha2 normal height light ao normal_mask1 normal_mask2 normal1 normal2'.split()


def material_table(raw,origin,version,sections,reference,string,data,report):
    def u32(offset):
        return struct.unpack_from('<I',raw,offset)[0]
    def scalar(at):
        return struct.unpack_from('<f',raw,at)[0]
    def layers(slots):
        result={}
        for key,at in slots:
            layer=reference(at,'LAYR')
            if not layer:
                continue
            if layer['count']!=1 or layer['version'] not in (20,21,22,23,24,25,26):
                report['unsupported'].append(dict(reason='layer_layout',section=layer))
                continue
            p=layer['offset']
            if p+48>layer['end']:
                raise ValueError('Truncated LAYR')
            result[key]=dict(path=string(p+4),section=layer['index'],flags=u32(p+36),
                             uv=u32(p+40),channels=u32(p+44))
        return result
    table=origin+(288 if version==20 else 300)
    refs=reference(table,'MATM')
    slots=[]
    if refs:
        slots=[struct.unpack_from('<II',raw,p) for p in data(refs,8)]
    families={}
    decoded=[]
    for kind,(tag,strides) in FAMILIES.items():
        section=reference(table+12*kind,tag)
        if not section or section['version'] not in strides:
            continue
        ver=section['version']
        entries=[]
        for p in data(section,strides[ver]):
            record=dict(family=tag,version=ver)
            if kind==1:
                record['name']=string(p,material_name=True)
                names=LAYERS[:18 if ver>=19 else 14]
                if ver<16:
                    names.remove('gloss')
                first=p+(64 if ver>=20 else 52)
                record.update(blend=u32(p+20),flags=u32(p+16),cutout=u32(p+40)&255,
                              layers=layers((name,first+12*i) for i,name in enumerate(names)))
            else:
                record['name']=string(p,material_name=True)
                if kind==2:
                    record.update(strength=scalar(p+24),layers=layers([('normal',p+36),('strength',p+48)]))
                elif kind==3:
                    links=reference(p+16,'CMS_')
                    record['parts']=[]
                    if links and links['version']!=0:
                        report['unsupported'].append(dict(reason='composite_version',section=links))
                    elif links:
                        for q in data(links,24):
                            slot=u32(q)
                            if slot>=len(slots):
                                raise ValueError('Composite material slot out of bounds')
                            record['parts'].append(dict(slot=slot,alpha=scalar(q+12)))
                elif kind==5:
                    record.update(density=scalar(p+28),layers=layers([('color',p+40),('aux1',p+52),('aux2',p+64)]))
            entries.append(record)
        decoded.append(section['index'])
        families[kind]=entries
    materials=[]
    for kind,index in slots:
        values=families.get(kind,[])
        if index>=len(values):
            report['unsupported'].append(dict(reason='unresolved_material',family=kind,material_index=index))
            materials.append(dict(family='unknown'))
        else:
            materials.append(values[index])
    return dict(slots=materials,decoded_sections=decoded)


def flattened(slots,slot,seen=()):
    if slot in seen or len(seen)>24 or not 0<=slot<len(slots):
        raise ValueError('Invalid composite material graph')
    current=slots[slot]
    if current['family']!='CMP_':
        yield current,1.
    else:
        for part in current['parts']:
            for material,alpha in flattened(slots,part['slot'],seen+(slot,)):
                yield material,alpha*part['alpha']
