from __future__ import annotations

from collections import Counter
from pathlib import Path
from openpyxl import load_workbook
from .mapping import SOURCE_KEYS, normalize_row


def iter_workbook(path: Path, source_code: str):
    workbook=load_workbook(path,read_only=True,data_only=True)
    try:
        if '登记主表' not in workbook.sheetnames:
            raise ValueError('未找到登记主表')
        supplemental={}
        related={'hubei':('权利主体','权利主体.name'),'fujian':('申请主体','主体.subjectName')}.get(source_code)
        if related and related[0] in workbook.sheetnames:
            related_rows=workbook[related[0]].iter_rows(values_only=True)
            rh=[str(x).strip() if x is not None else '' for x in next(related_rows)]
            if 'source_id' not in rh or related[1] not in rh: raise ValueError('主体关联字段缺失')
            for values in related_rows:
                key, name=values[rh.index('source_id')],values[rh.index(related[1])]
                if key is not None and name:
                    names=supplemental.setdefault(str(key),[])
                    if str(name) not in names:names.append(str(name))
        sheet=workbook['登记主表']
        rows=sheet.iter_rows(values_only=True)
        headers=[str(x).strip() if x is not None else '' for x in next(rows)]
        if SOURCE_KEYS[source_code] not in headers:
            raise ValueError('缺少地区来源主键')
        if len([x for x in headers if x]) != len(set(x for x in headers if x)):
            raise ValueError('表头字段重复')
        for values in rows:
            if not any(value is not None for value in values):continue
            raw={name:value for name,value in zip(headers,values) if name and value is not None}
            key=str(raw.get(SOURCE_KEYS[source_code],''))
            if supplemental.get(key) and not any(raw.get(x) for x in ('登记主体','登记主体名称','申请主体','申请人','登记主体_列表','申请人名称')):
                raw['登记主体']='；'.join(supplemental[key])
            yield normalize_row(source_code,raw)
    finally:
        workbook.close()


def preview_workbook(path: Path, source_code: str) -> dict:
    seen=set(); duplicates=0; total=0; missing_title=0; invalid=0; states=Counter()
    for row in iter_workbook(path,source_code):
        total+=1
        if row['identity_hash'] in seen:duplicates+=1
        seen.add(row['identity_hash'])
        if not row['title']:missing_title+=1
        states['visible' if row['visible'] else 'not_visible']+=1
        if row['registered_on'] is None:invalid+=1
    return {'records':total,'unique_ids':len(seen),'duplicate_ids':duplicates,
            'missing_title':missing_title,'date_unavailable':invalid,'visibility':dict(states)}
