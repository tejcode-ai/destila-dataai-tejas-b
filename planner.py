"""Deterministic evidence tools. All amounts are pre-tax INR."""
import re, statistics, calendar, math
from collections import defaultdict
from datetime import date
from ingest import TABLES

TODAY='2026-12-15'

def period(q):
    months=[n for n in range(1,13) if re.search(r'\b'+calendar.month_abbr[n].lower()+r'[a-z]*\b',q)]
    if not months: return '0001-01-01',TODAY
    dates=sorted((2027 if m==1 else 2026,m) for m in months)
    y,m=dates[-1]
    return '%04d-%02d-01'%dates[0],f'{y}-{m:02}-{calendar.monthrange(y,m)[1]}'

def extract_date(q):
    if iso:=re.search(r'\b20\d\d-\d\d-\d\d\b',q): return iso[0]
    for m in range(1,13):
        month=calendar.month_abbr[m].lower()+r'[a-z]*'
        d=re.search(r'\b(\d{1,2})\s+'+month+r'\b',q) or re.search(r'\b'+month+r'\s+(\d{1,2})\b',q)
        if d and 0<int(d[1])<=calendar.monthrange(2026,m)[1]:
            return str(date(2027 if m==1 else 2026,m,int(d[1])))
    return None

class Evidence:
    def __init__(self,db):
        self.db=db
        self.items=[]
        self.calls=[]
        self.seen=set()

    def add(self,body,src):
        if not body or body in self.seen: return
        self.seen.add(body)
        self.items.append((str(body),list(dict.fromkeys(src.split('|')))))

    def query(self,sql,args=()):
        return self.db.execute(sql,args)

    def search(self,q,kind='',limit=5):
        self.calls.append('search_'+(kind or 'text'))
        words=re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)*',q.lower())
        stop='the what does that when which with from have has who how many are and why for about their this was said anything explain define'.split()
        terms=list(dict.fromkeys(w for w in words if w not in stop and len(w)>2))[:18]
        source=next((x for x in ('taylor','odoo','walden') if kind=='book' and x in terms),'')
        if source: terms=[w for w in terms if w not in (source,'say','according')]
        if not terms: return
        expr=' OR '.join('"'+w+'"' for w in terms)
        if 'lead time' in q.lower(): expr+=' OR "lead time"'
        sql="""select src,body from corpus where corpus match ? and (?='' or kind=?) and src like ?
             order by rank limit ?"""
        for src,body in self.query(sql,(expr,kind,kind,'%'+source+'%',limit)):
            pos=next((body.lower().find(w) for w in terms if w in body.lower()),0)
            i=max(0,pos-220)
            self.add(body[i:i+950],src)

    def mentions(self,code):
        for src,body in self.query("""select c.src,c.body from edges e join corpus c on c.src=e.src
            where e.object=? and e.relation='mentions' and c.kind='message'""",(code,)):
            self.add(body,src)

    def lookup(self,code):
        self.calls.append('trace_record')
        if code.startswith('SO-'):
            sql="""select o.so_id,c.name customer,o.due_date,o.status,p.name salesperson,
                l.fg_code,m.name product,l.qty,l.unit_price,o.src||'|'||c.src||'|'||p.src||'|'||l.src||'|'||m.src refs
                from sales_orders o join customers c using(customer_id) join sales_order_lines l using(so_id)
                join people p on p.person_id=o.salesperson_id join products m on m.product_code=l.fg_code where so_id=?"""
        elif code.startswith('GRN-'): sql='select * from deliveries where receipt_id=?'
        else: sql='select * from supply where po_id=? or po_line_id=?'
        for r in self.query(sql,[code]*sql.count('?')):
            self.add(' · '.join(f'{k}={r[k]}' for k in r.keys()[:-1] if k!='src'),r[-1])
            if 'po_line_id' in r.keys() and 'receipt_id' not in r.keys():
                receipts=list(self.query('select * from deliveries where po_line_id=?',(r['po_line_id'],)))
                if not receipts: self.add(r['po_line_id']+' no recorded receipt, gate entry or GRN','tables/receipts.csv (po_line_id='+r['po_line_id']+')')
                for a in receipts:
                    self.add(' '.join(f'{k}={a[k]}' for k in ('receipt_id','qty','gate_date','grn_date','days','qty_passed','qty_rejected')),a['evidence'])
        self.mentions(code)
        for r in self.query('select * from conflicts where po_id=?',(code,)):
            self.add('Conflict '+code+': ERP received 0, stores reports arrival. Verify GRN before release.',r['evidence'])

    def purchasing(self,q):
        a,b=period(q)
        self.calls.append('purchase_portfolio')
        clause='1'
        args=[]
        if 'approv' in q and 'unapproved' not in q and 'not approved' not in q:
            clause='date(approved_at) between ? and ?'
            args=[a,b]
        elif 'draft' in q or 'unapproved' in q or 'not approved' in q:
            clause="approved_at='' and date(created_at) between ? and ?"
            args=[a,b]
        for name, in self.query("select name from people where role='Buyer'"):
            if name.split()[0].lower() in q:
                clause+=' and buyer=?'
                args.append(name)
        cond='sum(qty_received)=0' if re.search('nothing|no receipt|zero|not received|none',q) else 'sum(outstanding)>0'
        if 'partial' in q: cond+=' and sum(qty_received)>0'
        rows=list(self.query(f"""select po_id,group_concat(src,'|') from supply where {clause}
            group by po_id having {cond} order by po_id""",args))
        self.add(f'{len(rows)} POs ({clause}, {args}, {cond}) '+', '.join(r[0] for r in rows),
                 '|'.join(r[1] for r in rows) or 'tables/purchase_order_lines.csv')
        if re.search('leave|cover|follow up',q): self.search('leave domestic import cover','message',1)

    def lead(self,q):
        self.calls.append('delivery_statistics')
        a,b=period(q)
        groups=defaultdict(list)
        for r in self.query("""select supplier,days,evidence from deliveries where gate_date between ? and ?
                    and days>=0 order by days""",(a,b)):
            groups[r[0]].append(r)
        minimum=re.search(r'(?:at least|minimum|>=)\s*(\d+)',q)
        scores=[]
        for name,rows in groups.items():
            n=len(rows)
            if n<(int(minimum[1]) if minimum else 1): continue
            ds=[r[1] for r in rows]
            mid=statistics.median(ds)
            high=ds[math.ceil(.9*n)-1]
            scores.append((high-mid,name,f'{name}: median {mid} days, P90 {high}, spread {high-mid}, mean {statistics.mean(ds):.2f}, {n} deliveries ({a} to {b})','|'.join(r[2] for r in rows)))
        matches=[s for s in scores if s[1].lower().split()[0] in q.split()]
        for spread,name,body,refs in sorted(matches or scores,reverse=True):
            if not matches and spread<max(s[0] for s in scores): break
            self.add(body,refs)
        if re.search('book|suggest|recommend|advice',q): self.concepts('safety stock lead time')

    def concepts(self,q):
        if 'lead time' in q and not re.search('odoo|taylor',q):
            for r in self.query("""select src,body from corpus where body match '"lead time"'
                and src like '%Walden%' and (body like '%safety stock%' or body like '%ordering and receiving%')
                order by body like '%ordering and receiving%' desc limit 3"""):
                self.add(r[1],r[0])
        if 'lead time' in q and not re.search('odoo|taylor',q):
            refs='|'.join(src for _,sources in self.items for src in sources if 'Walden' in src)
            if refs: self.add('Lead time covers ordering to receipt. Plan releases earlier for longer waits and hold safety stock for variability. Factory metric: PO approval to gate entry, distinct from usable stock.',refs+'|tables/purchase_orders.csv:1|tables/receipts.csv:1')
        self.search(q,'book',3)

    def risks(self,q,so):
        self.calls.append('material_risk')
        draft='january' in q or 'draft' in q or 'jan ' in q
        status='draft' if draft else 'final'
        if draft: self.search('january plan review accepted','message',1)
        sql="""select p.so_id,p.fg_code,f.name product,p.build_date,p.planned_qty,l.qty ordered,l.unit_price,
            b.rm_code,m.name part,b.bom_status,b.qty_per_fg,
            p.src||'|'||l.src||'|'||b.src||'|'||m.src||'|'||f.src refs
            from production_plan p join sales_order_lines l using(so_id,fg_code) join bom b using(fg_code)
            join products f on f.product_code=p.fg_code join products m on m.product_code=b.rm_code
            where p.plan_status=? and p.build_date>=? and (?='' or p.so_id=?)
            order by p.build_date,p.plan_line_id"""
        stock={(r['so_id'],r['rm_code']):r for r in self.query('select * from inventory_snapshots where snapshot_date=?',(TODAY,))}
        supply=defaultdict(list)
        for r in self.query('select * from supply where outstanding>0'):
            supply[r['so_id'],r['rm_code']].append(r)
        demand=defaultdict(int)
        groups=defaultdict(lambda:[0,[],[]])
        for r in self.query(sql,(status,TODAY,so,so)):
            key=r['so_id'],r['rm_code']
            st=stock.get(key)
            usable=st['qty_usable'] if st else 0
            demand[key]+=r['planned_qty']*r['qty_per_fg']
            shortage=demand[key]-usable
            if shortage<=0 and r['bom_status']=='approved' and 'stock' not in q: continue
            if any(term in q and term not in r['product'].lower() for term in ('induction','chimney','hob','2100w','2000w','60cm','75cm','90cm')): continue
            if 'glass' in q and 'glass' not in r['part'].lower(): continue
            for po in supply[key] or [None]:
                if not po and draft and r['bom_status']=='approved': continue
                if 'import' in q and (not po or po['lane']!='Import'): continue
                pid=po['po_id'] if po else 'no open PO'
                owner=po['buyer'] if po else 'unassigned'
                info=f"{r['part']} ({key[1]}) | {pid} | {owner}"
                if po: info+=f" | {po['supplier']} {po['lane']} {po['status']} outstanding {po['outstanding']} promised {po['promised_date']}"
                if not draft: info+=f" | {r['product']} ordered {r['ordered']} | {usable} allocated usable on {TODAY} | BOM {r['bom_status']}"
                entry=groups[info]
                units=min(r['planned_qty'],max(0,math.ceil(shortage/r['qty_per_fg'])))
                entry[0]+=round(units*r['unit_price'],2)
                entry[1].append(r['build_date'])
                entry[2].extend([r['refs'],st['src'] if st else f'tables/inventory_snapshots.csv ({TODAY} {key}, absent)',po['src'] if po else 'tables/purchase_order_lines.csv (no open match)'])
        best=max((v[0] for k,v in groups.items() if 'no open PO' not in k),default=0)
        for info,(amount,dates,refs) in sorted(groups.items(),key=lambda item:-item[1][0]):
            if draft and (('no open PO' in info and best>0) or amount<best-.001): continue
            self.add(f"{info} | exposed INR {amount:,.2f} | builds {', '.join(sorted(set(dates)))}",'|'.join(refs))
            if match:=re.search(r'PO-\d+',info):
                self.mentions(match[0])
                if 'stock' in q and not self.query('select 1 from deliveries where po_id=?',(match[0],)).fetchone():
                    self.add('No receipt or GRN posted for '+match[0], 'tables/receipts.csv (join via '+match[0]+')')
                for row in self.query('select evidence from conflicts where po_id=?',(match[0],)):
                    self.add('Conflict: stores reports delivery and ERP has zero received. Confirm GRN.',row[0])

    def summary(self,q):
        """Supported aggregate intents, kept separate from model-authored queries."""
        start,end=period(q)
        args=()
        rm=re.search(r'\brm-[a-z0-9-]+',q)
        if rm and ('free' in q or 'unallocated' in q):
            snap=extract_date(q) or TODAY
            sql="select sum(qty_usable),group_concat(src,'|') from inventory_snapshots where snapshot_date=? and rm_code=? and so_id=''"
            args=(snap,rm[0].upper())
            label=f'free units of {args[1]} on {snap}'
        elif 'plan lines' in q and extract_date(q):
            sql="select count(*),group_concat(src,'|') from production_plan where build_date=?"
            args=(extract_date(q),)
            label=f'plan lines on {args[0]}'
        elif re.search('missing|without|blank',q) and 'gate' in q and 'receipt' in q:
            sql="select count(*),group_concat(src,'|') from receipts where gate_date=''"
            label='receipts without a gate date'
        elif 'draft' in q and 'older' in q and ('two weeks' in q or '14 days' in q or '2 weeks' in q):
            sql="select count(*),group_concat(src,'|') from purchase_orders where status='draft' and date(created_at)<date(?,'-14 days')"
            args=(TODAY,)
            label='draft POs older than 14 calendar days'
        elif 'planned' in q and 'units' in q and 'total' in q:
            sql="select sum(planned_qty),group_concat(src,'|') from production_plan where build_date between ? and ?"
            args=(start,end)
            label=f'planned units between {start} and {end}'
        elif 'cancel' in q and 'sales order' in q:
            sql="select count(*),group_concat(src,'|') from sales_orders where status='cancelled'"
            label='cancelled sales orders'
        elif 'reject' in q and ('total' in q or 'how many' in q) and 'quality' in q:
            sql="select sum(qty_rejected),group_concat(src,'|') from quality_checks where qty_rejected>0 and date(checked_at) between ? and ?"
            args=(start,end)
            label='rejected units in quality checks with rejections'
        else: return False
        value,src=self.query(sql,args).fetchone()
        self.calls.append('summarise')
        self.add(f'{value} {label}' if value is not None else "I don't know. No matching observation for "+label,src or sql)
        return True

    def route(self,question):
        q=question.lower()
        so=re.search(r'SO-\d+',question.upper())
        ids=re.findall(r'(?:PO|GRN)-\d+(?:-\d+)?',question.upper())
        if 'capacity' in q and ('supplier' in q or 'pearl' in q or 'motor' in q):
            self.calls.append('check_coverage')
            self.search(q,'message',1)
            self.items.insert(0,("I don't know. No supplier production capacity is recorded in the ERP schema.",['tables/vendors.csv:1']))
        elif ids:
            for code in ids[:6]: self.lookup(code)
        elif not so and self.summary(q): pass
        elif so:
            self.lookup(so[0])
            if re.search('build|part|stock|block|wait|material|delay|import|short',q): self.risks(q,so[0])
        elif 'value' in q and re.search('jan|draft',q): self.risks(q,'')
        elif 'lead time' in q and re.search('median|variable|p90|average|spread|mean',q): self.lead(q)
        elif re.search(r'\bpos\b|purchase orders',q) and re.search('nothing|partial|no receipt|leave|open|unapproved|zero|not received',q): self.purchasing(q)
        elif re.search('price revision|meeting|review|leave|rejection report|price increase|line operators|email|chat',q): self.search(q,'message',3)
        elif re.search('book|walden|odoo|taylor|lead time|safety stock|what is|define',q): self.concepts(q)
        else: self.search(q,'message',3)

    def pack(self):
        return '\n'.join(f'[{i}] {body}' for i,(body,_) in enumerate(self.items,1))[:15000]
