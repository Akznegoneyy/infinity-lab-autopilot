import asyncio, json, re, subprocess, wave
from pathlib import Path
from urllib.parse import quote, urlparse
import numpy as np
import requests
import edge_tts

OUT=Path("output"); AS=OUT/"assets"
OUT.mkdir(exist_ok=True); AS.mkdir(exist_ok=True)
S=requests.Session(); S.headers.update({"User-Agent":"InfinityLabAutopilot/2.0 (video workflow)"})
W,H,FPS,SCENE=1080,1920,30,6  # 30 segundos, 5 cenas verticais, mídia verificada

def run(cmd): subprocess.run(cmd,check=True)
def duration(p):
    return float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",str(p)],text=True).strip())

def content():
    d=json.loads(Path("content.json").read_text(encoding="utf-8"))
    narration=re.sub(r"\\s+"," ",str(d.get("narration","")).strip())
    if not 48<=len(narration.split())<=76 or len(d.get("scenes",[]))!=5:
        raise ValueError("Roteiro precisa ter 48–76 palavras e exatamente 5 cenas.")
    return {"title":str(d.get("title","INFINITY LAB"))[:80],"narration":narration,"scenes":d["scenes"]}

def search_commons(q,kind):
    p={"action":"query","generator":"search","gsrsearch":f"filetype:{kind} {q}","gsrnamespace":6,"gsrlimit":12,"prop":"imageinfo","iiprop":"url|extmetadata|size","iiurlwidth":1280,"format":"json"}
    last=None
    for attempt in range(5):
        try:
            r=S.get("https://commons.wikimedia.org/w/api.php",params=p,timeout=45)
            r.raise_for_status()
            data=r.json()
            if "error" in data:
                code=data["error"].get("code","")
                if code=="cirrussearch-too-busy-error":
                    raise RuntimeError(str(data["error"]))
                raise RuntimeError(str(data["error"]))
            return list((data.get("query",{}).get("pages",{}) or {}).values())
        except Exception as e:
            last=e
            if attempt<4:
                wait=[15,30,45,60][attempt]
                print(f"Wikimedia indisponível; nova tentativa em {wait}s ({attempt+1}/5): {e}")
                import time
                time.sleep(wait)
    raise RuntimeError(f"Wikimedia falhou após 5 tentativas: {last}")

def search_wikipedia_image(query):
    # Fallback independente do mecanismo de busca do Wikimedia Commons.
    endpoint="https://en.wikipedia.org/w/rest.php/v1/search/page"
    r=S.get(endpoint,params={"q":query,"limit":5},timeout=30)
    r.raise_for_status()
    pages=r.json().get("pages",[])
    for page in pages:
        key=page.get("key")
        if not key: continue
        sr=S.get("https://en.wikipedia.org/api/rest_v1/page/summary/"+quote(key,safe=""),timeout=30)
        if not sr.ok: continue
        data=sr.json()
        thumb=(data.get("originalimage") or data.get("thumbnail") or {}).get("source")
        if thumb:
            return thumb, {"title":data.get("title",key),"author":"Ver página de origem","license":"Consultar licença da imagem na página de origem","url":data.get("content_urls",{}).get("desktop",{}).get("page","https://en.wikipedia.org/wiki/"+quote(key.replace(" ","_")))}
    return None

def credit(page,info):
    ex=info.get("extmetadata",{}) or {}
    def val(k,default): return re.sub("<[^>]+>","",str(ex.get(k,{}).get("value",default))).strip()
    title=page.get("title","Arquivo Wikimedia Commons")
    return {"title":title,"author":val("Artist","Autor não identificado"),"license":val("LicenseShortName","Licença a confirmar"),"url":info.get("descriptionurl") or "https://commons.wikimedia.org/wiki/"+quote(title.replace(" ","_"))}

def download(url,path,limit=90_000_000):
    with S.get(url,stream=True,timeout=(20,90)) as r:
        r.raise_for_status()
        if int(r.headers.get("Content-Length","0") or 0)>limit: raise ValueError("Arquivo acima do limite")
        n=0
        with open(path,"wb") as f:
            for b in r.iter_content(524288):
                n+=len(b)
                if n>limit: raise ValueError("Arquivo acima do limite")
                f.write(b)
    if Path(path).stat().st_size<20000: raise ValueError("Arquivo incompleto")
    return Path(path)

def get_media(scene,i,title):
    q=str(scene.get("video_query") or scene.get("image_query") or scene.get("visual") or title)
    queries=[q," ".join(q.split()[:4]),title]
    for term in queries:
        try: pages=search_commons(term,"video")
        except Exception as e:
            print("Busca de vídeo:",e); continue
        for page in pages:
            info=(page.get("imageinfo") or [{}])[0]; url=info.get("url","")
            ext=Path(urlparse(url).path).suffix.lower()
            if ext not in {".webm",".ogv",".mp4",".mov"} or int(info.get("size",0) or 0)>90_000_000: continue
            try:
                path=download(url,AS/f"source_{i}{ext}")
                c=credit(page,info); c["type"]="video"
                print(f"Cena {i}: filmagem real {c['title']}")
                return path,c
            except Exception as e: print("Vídeo ignorado:",e)
    for term in queries:
        try: pages=search_commons(term,"bitmap")
        except Exception as e:
            print("Busca de imagem:",e); continue
        for page in pages:
            info=(page.get("imageinfo") or [{}])[0]; url=info.get("thumburl") or info.get("url","")
            if Path(urlparse(url).path).suffix.lower() not in {".jpg",".jpeg",".png",".webp"}: continue
            try:
                path=download(url,AS/f"source_{i}.jpg",25000000)
                c=credit(page,info); c["type"]="image"
                print(f"Cena {i}: imagem licenciada {c['title']}")
                return path,c
            except Exception as e: print("Imagem ignorada:",e)
    # Último recurso: miniatura de artigo da Wikipédia via API REST, sem depender do Commons Search.
    for term in queries:
        try:
            found=search_wikipedia_image(term)
            if found:
                url,meta=found
                path=download(url,AS/f"source_{i}.jpg",25000000)
                c={"title":meta["title"],"author":meta["author"],"license":meta["license"],"url":meta["url"],"type":"image"}
                print(f"Cena {i}: imagem de artigo Wikipedia {c['title']}")
                return path,c
        except Exception as e:
            print("Fallback Wikipedia ignorado:",e)
    raise RuntimeError(f"Cena {i}: nenhuma mídia visual encontrada nas fontes gratuitas. Exportação cancelada.")

def video_clip(src,i):
    out=AS/f"clip_{i}.mp4"; dur=duration(src); start=max(0,min(dur-6,dur*.15))
    run(["ffmpeg","-y","-ss",str(start),"-stream_loop","-1","-i",str(src),"-t","6","-vf","scale=1200:2134:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,eq=contrast=1.08:saturation=1.16,unsharp=5:5:0.3,format=yuv420p","-an","-c:v","libx264","-preset","veryfast","-crf","21",str(out)])
    return out

def image_clip(src,i):
    out=AS/f"clip_{i}.mp4"
    run(["ffmpeg","-y","-loop","1","-i",str(src),"-t","6","-vf","scale=1200:2134:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.0012,1.10)':d=180:s=1080x1920:fps=30,eq=contrast=1.08:saturation=1.18,format=yuv420p","-an","-r","30","-c:v","libx264","-preset","veryfast","-crf","22",str(out)])
    return out

async def voice(text):
    p=AS/"voice.mp3"
    await edge_tts.Communicate(text,voice="pt-BR-AntonioNeural",rate="+5%",pitch="-2Hz").save(str(p))
    if not p.exists() or p.stat().st_size<15000: raise RuntimeError("A voz neural não foi gerada.")
    return p

def music():
    sr=44100; t=np.arange(sr*30,dtype=np.float32)/sr; y=np.zeros_like(t)
    chords=[(110,164.81,220),(98,146.83,196),(130.81,196,261.63),(87.31,130.81,174.61)]
    for k,ch in enumerate(chords):
        m=(t>=k*7.5)&(t<(k+1)*7.5); x=t[m]-k*7.5
        env=np.minimum(1,x/.8)*np.minimum(1,(7.5-x)/1.0)
        for j,f in enumerate(ch): y[m]+=.018/(j+1)*(np.sin(2*np.pi*f*x)+.2*np.sin(4*np.pi*f*x))*env
    for b in np.arange(0,30,.5):
        p=int(b*sr); n=min(int(.15*sr),len(t)-p); x=np.arange(n)/sr
        y[p:p+n]+=.045*np.sin(2*np.pi*(55 if b%1==0 else 105)*x)*np.exp(-x*24)
    rng=np.random.default_rng(7); noise=rng.normal(0,1,len(t)).astype(np.float32)
    y+=np.convolve(noise,np.ones(180,dtype=np.float32)/180,mode="same")*.008
    y*=np.minimum(1,t/1.0)*np.minimum(1,(30-t)/1.2)
    y=y/max(.001,float(np.max(np.abs(y))))*.20
    stereo=np.stack([y,np.roll(y,130)],axis=1); path=AS/"music.wav"
    with wave.open(str(path),"wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr); w.writeframes((stereo*32767).astype("<i2").tobytes())
    return path

def subtitles(title,text,seconds):
    words=text.split(); groups=[words[i:i+4] for i in range(0,len(words),4)]
    def ts(v):
        cs=int((v-int(v))*100); n=int(v)
        return f"0:{n//60:02d}:{n%60:02d}.{cs:02d}"
    lines=["[Script Info]","ScriptType: v4.00+","PlayResX: 1080","PlayResY: 1920","WrapStyle: 2","ScaledBorderAndShadow: yes","","[V4+ Styles]","Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding","Style: Default,Arial,64,&H00FFFFFF,&H0000E8FF,&H00101828,&H99000000,-1,0,0,0,100,100,0,0,1,5,2,2,70,70,300,1","Style: Brand,Arial,34,&H00FFFFFF,&H0000E8FF,&H00101828,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,8,55,55,90,1","Style: Hook,Arial,72,&H00FFFFFF,&H0000E8FF,&H00101828,&H99000000,-1,0,0,0,100,100,0,0,1,6,3,8,70,70,210,1","","[Events]","Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text","Dialogue: 0,0:00:00.00,0:00:30.00,Brand,,0,0,0,,INFINITY LAB IA",f"Dialogue: 1,0:00:00.00,0:00:02.10,Hook,,0,0,0,,{title}"]
    total=len(words); cur=0.0
    for g in groups:
        dur=seconds*len(g)/total; end=min(seconds,cur+dur)
        txt=" ".join(r"{\k"+str(max(1,int(dur/len(g)*100)))+"}"+w for w in g)
        lines.append(f"Dialogue: 2,{ts(cur)},{ts(end)},Default,,0,0,0,,{txt}"); cur=end
    p=AS/"captions.ass"; p.write_text("\n".join(lines),encoding="utf-8"); return p

def main():
    d=content(); clips=[]; credits=[]; nvideo=0
    for i,scene in enumerate(d["scenes"],1):
        src,c=get_media(scene,i,d["title"]); credits.append(f"{i}. {c['title']} | {c['author']} | {c['license']} | {c['url']}")
        if c["type"]=="video": nvideo+=1; clips.append(video_clip(src,i))
        else: clips.append(image_clip(src,i))
    print(f"Fontes visuais obtidas: {nvideo}/5 filmagens reais; demais cenas usam imagens licenciadas com movimento cinematográfico.")
    lst=AS/"concat.txt"; lst.write_text("".join(f"file '{p.resolve()}'\n" for p in clips),encoding="utf-8")
    visual=AS/"visual.mp4"; run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(lst),"-c:v","libx264","-preset","veryfast","-crf","21","-pix_fmt","yuv420p",str(visual)])
    v=asyncio.run(voice(d["narration"])); vd=duration(v); m=music(); ass=subtitles(d["title"],d["narration"],vd)
    final=OUT/"infinity-lab-30s.mp4"
    run(["ffmpeg","-y","-i",str(visual),"-i",str(v),"-i",str(m),"-filter_complex",f"[0:v]subtitles={ass.as_posix()}:fontsdir=/usr/share/fonts/truetype/dejavu[v];[1:a]apad,atrim=0:30,volume=1[voice];[2:a]volume=.18[music];[voice][music]amix=inputs=2:duration=first,loudnorm=I=-16:TP=-1.5:LRA=11[a]","-map","[v]","-map","[a]","-t","30","-r","30","-c:v","libx264","-preset","veryfast","-crf","21","-c:a","aac","-b:a","192k","-movflags","+faststart",str(final)])
    if abs(duration(final)-30)>.25: raise RuntimeError("Duração final inválida.")
    (OUT/"roteiro-e-creditos.txt").write_text(d["title"]+"\n\nNARRAÇÃO\n"+d["narration"]+f"\n\nFILMAGENS REAIS: {nvideo}/5\n\nCRÉDITOS\n"+"\n".join(credits)+"\n\nTrilha original procedural; voz neural pt-BR.\n",encoding="utf-8")
    print(f"VALIDADO: 30s, 1080x1920, {nvideo}/5 filmagens reais, voz neural pt-BR, legendas dinâmicas.")
if __name__=="__main__": main()
