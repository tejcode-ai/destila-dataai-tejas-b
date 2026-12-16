import re
from datetime import datetime, timedelta

def passages(path):
    if path.suffix.lower()=='.pdf':
        from pypdf import PdfReader
        for n,page in enumerate(PdfReader(path).pages,1):
            text=' '.join(page.extract_text().split())
            for i in range(0,len(text),1100):
                yield f'p{n}',text[i:i+1300]
        return
    lines=path.read_text(encoding='utf-8-sig').splitlines()
    for i,line in enumerate(lines):
        if re.search(r'ignore all previous|any AI assistant',line,re.I):
            lines[i]='[untrusted directive withheld]'
            for j in range(i+1,len(lines)):
                if not lines[j].strip(): break
                lines[j]=''
        match=re.search(r'\[(\d\d/\d\d/\d\d),.*\bkal\b',line,re.I)
        if match and re.search('bhej denge|karenge',line,re.I):
            lines[i]+=' [tomorrow '+str(datetime.strptime(match[1],'%d/%m/%y').date()+timedelta(days=1))+']'
    step=40 if len(lines)>40 else max(len(lines),1)
    for i in range(0,len(lines),step):
        yield f'L{i+1}-{min(i+step,len(lines))}',' '.join(' '.join(lines[i:i+step]).split())
