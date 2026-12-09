#!/usr/bin/env python3
"""Extrai as 80 questões de cada exame da OAB (PDF Tipo 1) e cruza com o gabarito.
Uso: python3 scripts/extrair_exames.py <dir_pdfs> <dir_saida>
O Exame 45 tem fonte sem mapeamento Unicode e é lido via OCR (pdftoppm + tesseract)."""
import re,sys,glob,json,os,subprocess,tempfile,unicodedata
import pdfplumber

PDFS={43:'OAB-43-1fase-tipo-1.pdf',44:'OAB-44-1fase-tipo-1.pdf',45:'OAB-45-1fase-tipo-1.pdf',
      46:'OAB-46-1fase-tipo-1.pdf',47:'7d502f11-d906-4378-bd43-27e0c854b981.pdf'}
ANO={43:2025,44:2025,45:2025,46:2026,47:2026}
DISC={'ESTATUTO DA OAB/CÓDIGO DE ÉTICA':'Ética','FILOSOFIA DO DIREITO':'Filosofia do Direito',
 'DIREITO CONSTITUCIONAL':'Constitucional','DIREITOS HUMANOS':'Direitos Humanos','DIREITO ELEITORAL':'Eleitoral',
 'DIREITO INTERNACIONAL':'Internacional','DIREITO FINANCEIRO':'Financeiro','DIREITO TRIBUTÁRIO':'Tributário',
 'DIREITO ADMINISTRATIVO':'Administrativo','DIREITO AMBIENTAL':'Ambiental','DIREITO CIVIL':'Civil',
 'ESTATUTO DA CRIANÇA E DO ADOLESCENTE':'ECA','DIREITO DO CONSUMIDOR':'Consumidor','DIREITO EMPRESARIAL':'Empresarial',
 'DIREITO PROCESSUAL CIVIL':'Processo Civil','DIREITO PENAL':'Penal','DIREITO PROCESSUAL PENAL':'Processo Penal',
 'DIREITO PREVIDENCIÁRIO':'Previdenciário','DIREITO DO TRABALHO':'Trabalho','DIREITO PROCESSUAL DO TRABALHO':'Processo do Trabalho'}

def colunas_texto(pdf):
    out=[]
    with pdfplumber.open(pdf) as p:
        for pg in p.pages:
            w,h=pg.width,pg.height
            for box in ((0,0,w/2,h),(w/2,0,w,h)):
                out.append(pg.crop(box).extract_text() or '')
    return out

def colunas_ocr(pdf):
    out=[]
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(['pdftoppm','-r','220','-png',pdf,d+'/p'],check=True)
        for f in sorted(glob.glob(d+'/p-*.png')):
            im=Image.open(f);w,h=im.size
            for j,box in enumerate(((0,0,w//2,h),(w//2,0,w,h))):
                c=f'{f}.{j}.png';im.crop(box).save(c)
                out.append(subprocess.run(['tesseract',c,'-','-l','por','--psm','4'],capture_output=True,text=True).stdout)
    return out

RUIDO=re.compile(r'(EXAME\s+D[EO]\s+ORDEM|TIPO\s*\d\s*[–-]|CONSELHO\s+FEDERAL|^OAB$|^SAB$|Ordem dos Advogados|^\W*\d{1,2}\s*$)',re.I)
def eh_ruido(l):
    if re.search(r'^Tipo\s+Branca(\s*[-–]\s*p[aá]gina.*)?$|^[–-]?\s*p[aá]gina\s*\d+|FGV\s+CONHECIMENTO|^\W*W7\b|^Realiza[cç][aã]o$',l.strip(),re.I): return True
    return bool(re.search(r'EXAME\s+D[EO]\s+ORDEM|TIPO\s*\d\s*[–-]\s*BRANCA|CONSELHO\s+FEDERAL|^(OAB|SAB|Ordem dos Advogados.*)$',l.strip(),re.I))

def questoes(cols):
    linhas=[]
    for c in cols:
        for l in c.split('\n'):
            l=l.strip()
            if re.match(r'^Question[aá]rio de percep',l,re.I): break
            if l and not eh_ruido(l): linhas.append(l)
        else: continue
        break
    # localiza início de cada questão: linha só com o número, em sequência
    pos={};i=0
    for n in range(1,81):
        j=i
        while j<len(linhas):
            if re.fullmatch(r'%d'%n,linhas[j]) and (n==1 or j>pos[n-1]):
                # o número deve ser seguido por texto e (para n>1) vir depois de alternativa D da anterior
                if n==1 or any(re.match(r'\(?D\)',x) for x in linhas[pos[n-1]:j]):
                    pos[n]=j;break
            j+=1
        else:
            # fallback (OCR pode truncar dígitos): primeira linha numérica curta após a alternativa D anterior
            j=i;achou=False
            while j<len(linhas):
                if re.fullmatch(r'\d{1,2}',linhas[j]) and n>1 and any(re.match(r'\(?D\)',x) for x in linhas[pos[n-1]:j]):
                    pos[n]=j;achou=True;break
                j+=1
            if not achou: raise SystemExit(f'questão {n} não localizada')
        i=pos[n]+1
    res={}
    for n in range(1,81):
        fim=pos[n+1] if n<80 else len(linhas)
        bloco=linhas[pos[n]+1:fim]
        # alternativas: linhas iniciando com (A) / A)
        idx=[]
        prox='A'
        for k,l in enumerate(bloco):
            m=re.match(r'^\(?\s*([A-D])\s*\)\s*(.*)',l)
            if m and m.group(1)==prox:
                idx.append(k);prox=chr(ord(prox)+1)
                if prox=='E':break
        if len(idx)!=4: raise SystemExit(f'questão {n}: {len(idx)} alternativas')
        enun=juntar(bloco[:idx[0]])
        alts=[]
        for a,k in enumerate(idx):
            f=idx[a+1] if a<3 else len(bloco)
            partes=bloco[k:f]
            partes[0]=re.sub(r'^\(?\s*[A-D]\s*\)\s*','',partes[0])
            alts.append(juntar(partes))
        res[n]=(enun,alts)
    return res

def juntar(ls):
    t=' '.join(ls)
    t=re.sub(r'(\w)- (\w)',lambda m:m.group(0),t)
    t=re.sub(r'\s+',' ',t).strip()
    return t

def gabarito(txt):
    sec=None;nums=None;res={};disc={};letras=[]
    def fecha():
        if sec and letras:
            a,b,nome=sec
            if len(letras)!=b-a+1: raise SystemExit(f'gabarito: {nome} {a}-{b} tem {len(letras)} letras')
            for k,x in enumerate(letras):
                res[a+k]=x;disc[a+k]=DISC[nome]
    for l in txt.split('\n'):
        l=l.strip()
        m=re.match(r'^(.+?)\s+(\d+)[–-](\d+)$',l)
        if m and m.group(1) in DISC:
            fecha();sec=(int(m.group(2)),int(m.group(3)),m.group(1));letras=[];continue
        if sec and re.fullmatch(r'([A-D—*]\s*)+',l): letras+=l.split()
    fecha()
    if sorted(res)!=list(range(1,81)): raise SystemExit('gabarito incompleto')
    return res,disc

def main(dpdf,saida):
    os.makedirs(saida,exist_ok=True)
    for n,f in PDFS.items():
        cols=colunas_ocr(os.path.join(dpdf,f)) if n==45 else colunas_texto(os.path.join(dpdf,f))
        qs=questoes(cols)
        g=glob.glob(os.path.join(dpdf,f'Gabarito OAB {n} *.pdf'))[0]
        with pdfplumber.open(g) as p: gt='\n'.join(pg.extract_text() or '' for pg in p.pages)
        gab,disc=gabarito(gt)
        lista=[]
        for k in range(1,81):
            e,a=qs[k];x=gab[k]
            anul=x in '—*'
            lista.append({'numero':k,'disciplina':disc[k],'enunciado':e,'alternativas':a,
                          'gabarito':'ANULADA' if anul else x,'artigo':'','comentario':''})
        with open(f'{saida}/oab-{n}.json','w',encoding='utf-8') as fh:
            json.dump({'exame':f'Exame {n} da OAB (1ª fase, Tipo 1)','ano':ANO[n],'questoes':lista},fh,ensure_ascii=False,indent=1)
        print(n,'ok',sum(1 for q in lista if q['gabarito']=='ANULADA'),'anulada(s)')
if __name__=='__main__': main(sys.argv[1],sys.argv[2])
