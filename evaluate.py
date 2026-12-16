"""Run a private question set against both methods, keeping outputs outside Git."""
import argparse,csv,os,re,statistics
from pathlib import Path
from ask import answer,ready

def grade(answer_text,expected,sources):
    text=answer_text.lower().replace('’',"'")
    text=re.sub(r'^\[\d+\] ','',text,flags=re.M)
    text=re.sub(r'(?<=\d),(?=\d{3}\b)','',text)
    groups=expected.lower().split('|')
    hits=[any(re.search(r'(?<![\w:/.-])'+re.escape(t)+r'(?![\w:/-])',text) if t.isdigit() else t in text for t in g.split('/')) for g in groups]
    if all(hits) and sources: return 'correct'
    if "don't know" in text: return "don't know"
    return 'partial' if any(hits) else 'wrong'

def run(folder,live):
    if live and not (os.getenv('OLLAMA_HOST') or os.getenv('OLLAMA_API_KEY')):
        raise SystemExit('Live run requires Ollama configuration')
    db=ready()
    name='eval_results' if not live else 'live_'+re.sub(r'\W','_',os.getenv('DESTILA_MODEL','default'))
    with (folder/'questions.tsv').open(encoding='utf-8-sig') as f:
        cases=list(csv.DictReader(f,delimiter='\t'))
    fields='category question expected method mode score seconds calls tokens sources answer'.split()
    with (folder/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fields)
        w.writeheader()
        for base in [False,True]:
            times=[]
            scores=[]
            for row in cases:
                res=answer(row['question'],db,base,not live)
                score=grade(res['answer'],row['expected'],res['sources'])
                scores.append(score)
                times.append(res['seconds'])
                w.writerow(dict(row,method='text' if base else 'graph',mode=res['mode'],score=score,
                    seconds=res['seconds'],calls=len(res['tool_calls']),tokens=res['tokens'],
                    sources=';'.join(res['sources']),answer=res['answer'][:16000] if live else '[offline evidence omitted]'))
                f.flush()
                if score!='correct': print(score,row['question'])
            print('text' if base else 'graph', {s:scores.count(s) for s in set(scores)},'median seconds',statistics.median(times))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true')
    p.add_argument('--folder',type=Path,default=Path('../03_evals'))
    args=p.parse_args()
    run(args.folder,args.live)
