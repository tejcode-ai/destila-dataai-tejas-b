"""Build or extend a source-addressed SQLite property graph."""
import csv, hashlib, json, math, os, re, sqlite3, sys
from pathlib import Path
from documents import passages

TABLES='bom customers inventory_snapshots people production_actuals production_plan products purchase_order_lines purchase_orders quality_checks receipts sales_order_lines sales_orders vendors'.split()
KEYS='product_code person_id customer_id vendor_id so_id po_id po_line_id receipt_id so_line_id plan_line_id'.split()
NUM='qty qty_per_fg planned_qty built_qty unit_price qty_received qty_passed qty_rejected qty_usable'.split()
ROOT=Path(os.getenv('DESTILA_DATA','data')).resolve()
DB=Path(os.getenv('DESTILA_DB',Path(__file__).parent/'.cache'/(hashlib.sha256(str(ROOT).encode()).hexdigest()[:16]+'-v4.db')))
CONCEPTS={'lead time':'purchase_orders.approved_at → receipts.gate_date','safety stock':'inventory_snapshots.qty_usable','bill of materials':'bom.qty_per_fg','quality':'quality_checks.qty_rejected','forecast':'production_plan.planned_qty'}
HEADERS={
    'bom':'fg_code rm_code qty_per_fg bom_version bom_status',
    'customers':'customer_id name segment',
    'inventory_snapshots':'snapshot_date rm_code so_id qty_usable',
    'people':'person_id name department role',
    'production_actuals':'build_date so_id fg_code built_qty',
    'production_plan':'plan_line_id plan_version plan_status build_date so_id fg_code planned_qty',
    'products':'product_code name type category uom',
    'purchase_order_lines':'po_line_id po_id rm_code qty unit_price promised_date qty_received',
    'purchase_orders':'po_id vendor_id buyer_id so_id created_at approved_at currency status',
    'quality_checks':'receipt_id checked_at qty_passed qty_rejected checked_by',
    'receipts':'receipt_id po_line_id gate_date grn_date qty',
    'sales_order_lines':'so_line_id so_id fg_code qty unit_price',
    'sales_orders':'so_id customer_id created_at due_date salesperson_id status',
    'vendors':'vendor_id name country lane',
}
IDENTITIES={
    'bom':('fg_code','rm_code','bom_version'),
    'inventory_snapshots':('snapshot_date','rm_code','so_id'),
    'quality_checks':('receipt_id',),
    **{name:(header.split()[0],) for name,header in HEADERS.items()
       if name not in ('bom','inventory_snapshots','quality_checks','production_actuals')},
}

def connect():
    DB.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(DB,timeout=60)
    db.row_factory=sqlite3.Row
    return db

def table_name(path,cols):
    return next((name for name,header in HEADERS.items() if cols==header.split()),None)

def rows(db,path,label):
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        cols=reader.fieldnames or []
        name=table_name(path,cols)
        if not name or not cols or any(not re.fullmatch('[a-z_]+',c) for c in cols):
            raise ValueError(f'Unknown CSV schema {label}')
        types=','.join(c+(' numeric' if c in NUM else ' text') for c in cols)
        constraint='' if name=='production_actuals' else f',unique({",".join(cols)})'
        db.execute(f'create table if not exists {name}({types},src text unique{constraint})')
        for c in cols:
            if c.endswith(('_id','_code','_date')) or c=='checked_by':
                db.execute(f'create index if not exists ix_{name}_{c} on {name}({c})')
        for i,row in enumerate(reader,2):
            src=f'{label}:{i}'
            if None in row or None in row.values(): raise ValueError(src)
            for c in cols:
                if c in NUM:
                    try:
                        value=float(row[c])
                        if not math.isfinite(value) or value<0: raise ValueError()
                    except ValueError:
                        raise ValueError(f'{src}: invalid numeric value for {c}') from None
            identity=IDENTITIES.get(name)
            if identity:
                where=' and '.join(f'{key}=?' for key in identity)
                existing=db.execute(f'select * from {name} where {where}',tuple(row[k] for k in identity)).fetchone()
                if existing and any(str(existing[c])!=row[c] and not (c in NUM and float(existing[c])==float(row[c])) for c in cols):
                    body=json.dumps(row,ensure_ascii=False)
                    db.execute('insert into record_conflicts values(?,?,?,?,?)',(name,'|'.join(row[k] for k in identity),existing['src'],src,body))
                    db.execute('insert into corpus values(?,?,?)',('row',src,name+' disputed record '+body))
                    continue
            cur=db.execute(f'insert or ignore into {name}({",".join(cols)},src) values({",".join("?" for _ in range(len(cols)+1))})',(*row.values(),src))
            if not cur.rowcount:
                db.execute('insert into duplicates values(?,?)',(src,str(row)))
                continue
            node=row[cols[0]] if cols[0] in KEYS and name!='quality_checks' else src
            links=[(node,c,v,src) for c,v in row.items() if v and (c.endswith(('_id','_code')) or c=='checked_by') and v!=node]
            db.executemany('insert into edges values(?,?,?,?)',links)
            db.execute('insert into corpus values(?,?,?)',('row',src,name+' '+' '.join(k+'='+v for k,v in row.items())))

def ingest(db,folder):
    if not folder.is_dir(): raise FileNotFoundError(folder)
    db.executescript("""
    create table if not exists duplicates(src,raw);
    create table if not exists record_conflicts(table_name,identity,original_src,src,body);
    create table if not exists files(label primary key,digest);
    create virtual table if not exists corpus using fts5(kind unindexed,src unindexed,body,tokenize='porter unicode61');
    create table if not exists edges(subject,relation,object,src);
    create index if not exists forward on edges(subject);
    create index if not exists backward on edges(object);
    """)
    changed=0
    with db:
        db.execute('begin immediate')
        for path in sorted(folder.rglob('*'),key=lambda p: (p.stem not in TABLES,str(p))):
            if path.suffix.lower() not in ('.csv','.txt','.md','.pdf','.rst') or not path.is_file(): continue
            label=path.relative_to(ROOT if path.is_relative_to(ROOT) else folder.parent).as_posix()
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            if db.execute('select 1 from files where label=? and digest=?',(label,digest)).fetchone(): continue
            if db.execute('select 1 from files where label=?',(label,)).fetchone():
                for t in TABLES:
                    if db.execute('select 1 from sqlite_master where name=?',(t,)).fetchone():
                        db.execute(f'delete from {t} where instr(src,?)=1',(label+':',))
                for t in ['edges','corpus','duplicates','record_conflicts']: db.execute(f'delete from {t} where instr(src,?)=1',(label+':',))
            if path.suffix.lower()=='.csv': rows(db,path,label)
            else:
                for pos,body in passages(path):
                    src=label+':'+pos
                    kind='message' if re.search('messages/|whatsapp|email|notes',label,re.I) else 'book'
                    db.execute('insert into corpus values(?,?,?)',(kind,src,body))
                    for code in set(re.findall(r'\b(?:PO|SO|GRN|RM)-[A-Z0-9-]+',body.upper())):
                        db.execute("insert into edges values(?,'mentions',?,?)",(src,code,src))
                    for concept,field in CONCEPTS.items():
                        if concept in body.lower():
                            db.execute("insert into edges values(?,'explains',?,?)",(src,concept,src))
                            db.execute("insert into edges values(?,'mapped_to',?,?)",(concept,field,src))
            db.execute('insert or replace into files values(?,?)',(label,digest))
            changed+=1
        for statement in VIEWS.strip().split(';'):
            if statement.strip(): db.execute(statement)
    return changed

VIEWS="""
create view if not exists supply as
select p.po_id,p.so_id,p.status,p.created_at,p.approved_at,p.currency,v.name supplier,v.country,v.lane,b.name buyer,b.department,
 l.po_line_id,l.rm_code,m.name part,l.qty,l.qty_received,l.unit_price,l.promised_date,
 l.qty-l.qty_received outstanding,p.src||'|'||l.src||'|'||v.src||'|'||b.src||'|'||m.src src
from purchase_orders p join purchase_order_lines l using(po_id)
join vendors v using(vendor_id) join people b on b.person_id=p.buyer_id join products m on m.product_code=l.rm_code;
create view if not exists deliveries as
select s.po_id,s.so_id,s.supplier,s.buyer,s.part,s.rm_code,s.lane,s.approved_at,s.promised_date,r.*,
 cast(julianday(r.gate_date)-julianday(date(s.approved_at)) as int) days,
 q.qty_passed,q.qty_rejected,q.checked_by,s.src||'|'||r.src||coalesce('|'||q.src,'') evidence
from supply s join receipts r using(po_line_id) left join quality_checks q using(receipt_id);
create view if not exists conflicts as
select distinct s.po_id,s.part,s.qty_received,c.body,s.src||'|'||c.src evidence from supply s
join edges e on e.object=s.po_id and e.relation='mentions' join corpus c on c.src=e.src
where s.qty_received=0 and (c.body like '%pcs pass%' or c.body like '%aa gayi%' or c.body like '%delivered%');
"""

def ready():
    db=connect()
    if not db.execute("select 1 from sqlite_master where name='supply'").fetchone(): ingest(db,ROOT)
    return db

if __name__=='__main__':
    db=connect()
    if len(sys.argv)>1 and Path(sys.argv[1]).resolve()!=ROOT and ROOT.is_dir(): ready()
    print('Files updated:',ingest(db,Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT))
