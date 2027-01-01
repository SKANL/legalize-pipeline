"""Collect official current-catalogue PDFs; produce resumable, provisional text snapshots."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from threading import Lock

import requests
from lxml import html
from legalize.fetcher.mx.client import FEDERAL, YUCATAN, MERIDA, DATE, clean
from legalize.fetcher.mx.parser import MexicoMetadataParser, MexicoTextParser
from legalize.transformer.markdown import render_norm_at_date
from legalize.models import NormStatus
from dataclasses import replace

YUC_LAWS = 'https://www.congresoyucatan.gob.mx/legislacion/leyes'
YUC_CONSTITUTION = 'https://www.congresoyucatan.gob.mx/legislacion'
MUNICIPAL_INDEX = 'https://portalciudadano.merida.gob.mx/regulaciones'


def get(url):
    response = requests.get(url, timeout=(15, 60), headers={'User-Agent':'Legalize-MX-research/0.1 (public legal document collection)'})
    response.raise_for_status()
    return response.content


def make_record(id_, title, url, catalog, group, publication, modified, rank, state='current'):
    return dict(id=id_, title=title, publication=publication, modified=modified or publication, url=url,
                catalog=catalog, jurisdiction={'federal':'','yucatan':'mx-yuc','merida':'mx-yuc-merida'}[group],
                department={'federal':'Cámara de Diputados','yucatan':'Congreso del Estado de Yucatán','merida':'Ayuntamiento de Mérida'}[group],
                rank=rank, state=state, status_basis='catalogue listing; validity not independently verified', group=group)


def federal(data):
    tree=html.fromstring(data, parser=html.HTMLParser(encoding='windows-1252'))
    for row in tree.xpath('//tr[td]'):
        cells=row.xpath('./td'); anchors=row.xpath('.//a[starts-with(@href,"pdf/")]')
        if len(cells)!=4 or not anchors: continue
        title_links=cells[1].xpath('.//a')
        if not title_links: continue
        title=clean(title_links[0]); pub=DATE.search(clean(cells[1])); mod=DATE.search(clean(cells[2]))
        if not pub: continue
        url=urljoin(FEDERAL,anchors[0].get('href')); key='MX-FED-'+Path(urlsplit(url).path).stem.upper()
        yield make_record(key,title,url,FEDERAL,'federal',pub.group(),mod.group() if mod else None,'codigo' if title.upper().startswith('CÓDIGO') else 'ley')


def state(data, catalog):
    tree=html.fromstring(data,parser=html.HTMLParser(encoding='utf-8'))
    for row in tree.xpath('//tr[td]'):
        cells=row.xpath('./td'); pdf=row.xpath('.//a[contains(translate(@href,"PDF","pdf"),".pdf")]')
        if len(cells)<5 or not pdf: continue
        title=clean(cells[1]); status=clean(cells[4]) if len(cells)==6 else ''
        if 'ABROGAD' in status.upper() or 'ABROGAD' in title.upper(): continue
        if len(cells)==6 and status.upper()!='VIGENTE': continue
        pub=clean(cells[2]); mod=clean(cells[3]); url=urljoin(catalog,pdf[0].get('href'))
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',pub) or pub=='0000-00-00': continue
        key='MX-YUC-'+clean(cells[0])+'-'+hashlib.sha256(title.casefold().encode()).hexdigest()[:10]
        group='merida' if re.search(r'MUNICIPIO\s+(?:DE\s+)?M[ÉE]RIDA\b',title,re.I) else 'yucatan'
        yield make_record(key,title,url,catalog,group,pub,mod if mod not in ('','0000-00-00') else None,'codigo' if catalog==YUCATAN else 'ley')


def catalog(cache):
    items=[]
    for url, reader, filename in [(FEDERAL,federal,'federal.html'),(YUCATAN,lambda x:state(x,YUCATAN),'yuc.html'),(YUC_LAWS,lambda x:state(x,YUC_LAWS),'yuc-laws.html')]:
        path=cache/filename
        raw=path.read_bytes() if path.exists() else get(url)
        path.write_bytes(raw)
        items.extend(reader(raw))
    items.append(make_record('MX-YUC-CONSTITUCION','Constitución Política del Estado de Yucatán','https://www.congresoyucatan.gob.mx/storage/documentos/constitucion.pdf',YUC_CONSTITUTION,'yucatan','1918-01-14','2026-09-04','constitucion'))
    items.append(make_record('MX-MERIDA-G932-CONSTRUCCIONES','Reglamento de Construcciones del Municipio de Mérida',MERIDA,MERIDA,'merida','2018-01-05','2018-01-05','reglamento','as_enacted'))
    out={}
    for r in items: out.setdefault(r['url'],r)
    return list(out.values())


io_lock=Lock(); pdf_lock=Lock(); host_locks={}; last={}


def process(r, out):
    key=r['id']; group=r['group']; dest=out/'documents'/group/(key+'.md'); rawpath=out/'pdf'/group/(key+'.pdf'); rep=out/'records'/group/(key+'.json')
    for p in (dest,rawpath,rep):p.parent.mkdir(parents=True,exist_ok=True)
    if rep.exists() and dest.exists() and rawpath.exists():return json.loads(rep.read_text())
    report=dict(r)
    try:
        host=urlsplit(r['url']).netloc
        with io_lock: lock=host_locks.setdefault(host,Lock())
        with lock:
            delay=1.0-(time.monotonic()-last.get(host,0))
            if delay>0:time.sleep(delay)
            last[host]=time.monotonic()
        data=rawpath.read_bytes() if rawpath.exists() else get(r['url'])
        if not data.startswith(b'%PDF-'):raise ValueError('Not a PDF')
        rawpath.write_bytes(data)
        report.update(pdf_bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
        # PDFium is not thread-safe. Serialize native extraction.
        with pdf_lock:
            meta=MexicoMetadataParser().parse(json.dumps(r).encode(),key)
            blocks,meta=MexicoTextParser().parse_norm_text(data,key,meta)
            md=render_norm_at_date(meta,blocks,meta.last_modified,include_all=True)
        dest.write_text(md,encoding='utf-8')
        report.update(status='extracted',pages=len(blocks),empty_pages=list(dict(meta.extra)['pages_without_text']),markdown_bytes=dest.stat().st_size)
    except Exception as exc:
        report.update(status='pdf_only' if rawpath.exists() else 'failed',error=f'{type(exc).__name__}: {exc}')
    rep.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f"{report['status'].upper()} {group} {key} {report.get('pages',0)} pages",flush=True)
    return report


def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--limit',type=int,default=0);args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=True); args.cache.mkdir(parents=True,exist_ok=True)
    rows=catalog(args.cache);(args.out/'catalog.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    from collections import Counter
    print('DISCOVERED',dict(Counter(r['group'] for r in rows)),flush=True)
    # Interleave sources, then independent workers for each site.
    groups=[[r for r in rows if r['group']==g] for g in ('federal','yucatan','merida')]; ordered=[]
    for i in range(max(map(len,groups))):
        ordered.extend(g[i] for g in groups if i<len(g))
    if args.limit:ordered=ordered[:args.limit]
    with ThreadPoolExecutor(max_workers=12) as pool:
        for f in as_completed([pool.submit(process,r,args.out) for r in ordered]):f.result()
    print('COMPLETE',flush=True)

if __name__=='__main__':main()
