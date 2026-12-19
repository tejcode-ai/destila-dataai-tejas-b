"""Run a private question set against both methods, keeping outputs outside Git."""
import argparse,csv,re,statistics,time,urllib.error
from pathlib import Path
from ask import answer,ready,configured,model_name,provider

def grade(answer_text,expected,sources):
    text=answer_text.lower().replace('’',"'")
    text=re.sub(r'^\[\d+\] ','',text,flags=re.M)
    text=re.sub(r'(?<=\d),(?=\d{3}\b)','',text)
    groups=expected.lower().split('|')
    hits=[any(re.search(r'(?<![\w:/.-])'+re.escape(t)+r'(?![\w:/-])',text) if t.isdigit() else t in text for t in g.split('/')) for g in groups]
    if all(hits) and sources: return 'correct'
    if "don't know" in text: return "don't know"
    return 'partial' if any(hits) else 'wrong'

def run(folder,live,offset=0,limit=None,method='both',resume=False,interval=0):
    if live and not configured():
        raise SystemExit('Live run requires API configuration for the selected provider')
    db=ready()
    name='eval_results' if not live else 'live_'+provider()+'_'+re.sub(r'\W','_',model_name())
    with (folder/'questions.tsv').open(encoding='utf-8-sig') as f:
        cases=list(csv.DictReader(f,delimiter='\t'))
    cases=cases[offset:None if limit is None else offset+limit]
    if not cases:
        raise SystemExit('No questions selected')
    if offset or limit is not None or method!='both':
        name+=f'_{method}_{offset}_{len(cases)}'
    fields='category question expected method mode score seconds calls tokens sources answer error'.split()
    output=folder/(name+'.csv')
    completed=set()
    if resume and output.exists():
        with output.open(encoding='utf-8-sig',newline='') as existing:
            reader=csv.DictReader(existing)
            if reader.fieldnames!=fields:
                raise SystemExit('Cannot resume a CSV from a different evaluation schema')
            completed={(r['question'],r['method']) for r in reader if not r['error']}
    append=resume and output.exists()
    with output.open('a' if append else 'w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fields)
        if not append: w.writeheader()
        for base in {'both':[False,True],'graph':[False],'text':[True]}[method]:
            method_name='text' if base else 'graph'
            times=[]
            scores=[]
            for row in cases:
                if (row['question'],method_name) in completed: continue
                try:
                    res=answer(row['question'],db,base,not live)
                except (urllib.error.URLError,TimeoutError,ValueError) as exc:
                    w.writerow(dict(row,method=method_name,mode='error',score='error',error=str(exc)))
                    f.flush()
                    print(method_name,'error',row['question'],str(exc))
                    if isinstance(exc,urllib.error.HTTPError) and exc.code in (401,403,429):
                        print('Stopped after authentication or rate-limit error. Resume after resolving it.')
                        return
                    continue
                score=grade(res['answer'],row['expected'],res['sources'])
                scores.append(score)
                times.append(res['seconds'])
                w.writerow(dict(row,method=method_name,mode=res['mode'],score=score,
                    seconds=res['seconds'],calls=len(res['tool_calls']),tokens=res['tokens'],
                    sources=';'.join(res['sources']),answer=res['answer'][:16000] if live else '[offline evidence omitted]'))
                f.flush()
                if score!='correct': print(score,row['question'])
                if live and interval: time.sleep(interval)
            if times:
                print(method_name,{s:scores.count(s) for s in set(scores)},'median seconds',statistics.median(times))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true')
    p.add_argument('--folder',type=Path,default=Path('../03_evals'))
    p.add_argument('--offset',type=int,default=0)
    p.add_argument('--limit',type=int)
    p.add_argument('--method',choices=['both','graph','text'],default='both')
    p.add_argument('--resume',action='store_true',help='Skip completed questions in the existing result file')
    p.add_argument('--interval',type=float,default=0,help='Seconds between live questions')
    args=p.parse_args()
    if args.offset<0 or (args.limit is not None and args.limit<=0) or args.interval<0:
        p.error('offset and interval must be nonnegative and limit must be positive')
    run(args.folder,args.live,args.offset,args.limit,args.method,args.resume,args.interval)
