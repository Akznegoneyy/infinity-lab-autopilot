import json, os, re, subprocess, time, wave, unicodedata
from pathlib import Path
from urllib.parse import urlparse
import numpy as np
import requests

OUT=Path("output"); AS=OUT/"assets"
OUT.mkdir(exist_ok=True); AS.mkdir(exist_ok=True)
S=requests.Session(); S.headers.update({"User-Agent":"InfinityLabAutopilot/2.0 (video workflow)"})
W,H,FPS=1080,1920,30
DURATION=20  # vídeo vertical de até 20 segundos

def terms(text):
    # Normaliza termos para comparar consultas e metadados de mídia.
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    tokens = re.findall(r"[a-z0-9]{3,}", text)
    # Corrige grafias comuns geradas em consultas em inglês sem ampliar o tema.
    aliases = {"chamaeleon": "chameleon", "chamelon": "chameleon", "cheetah": "cheetah"}
    tokens = [aliases.get(token, token) for token in tokens]
    stop = {"the","and","for","with","from","into","over","under","real","video","footage","film","scene"}
    return {token for token in tokens if token not in stop}

def run(cmd): subprocess.run(cmd,check=True)

def download(url, path, max_bytes=90000000):
    # Download seguro com timeout, tentativas e limite de tamanho.
    last_error = None
    for attempt in range(3):
        tmp = path.with_suffix(path.suffix + ".part")
        try:
            with S.get(url, stream=True, timeout=(20, 90)) as response:
                response.raise_for_status()
                ctype = response.headers.get("Content-Type", "").lower()
                if "text/html" in ctype or "application/json" in ctype:
                    raise RuntimeError(f"Resposta não é um arquivo de vídeo ({ctype}).")
                total = 0
                with open(tmp, "wb") as out:
                    for chunk in response.iter_content(chunk_size=1024*512):
                        if not chunk: continue
                        total += len(chunk)
                        if total > max_bytes: raise RuntimeError("Vídeo excede o limite de download.")
                        out.write(chunk)
            if total < 100000: raise RuntimeError("Arquivo baixado está vazio ou incompleto.")
            tmp.replace(path)
            return path
        except Exception as exc:
            last_error = exc
            tmp.unlink(missing_ok=True)
            if attempt < 2:
                import time
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Falha ao baixar vídeo: {last_error}")

def duration(p):
    return float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",str(p)],text=True).strip())

def content():
    d=json.loads(Path("content.json").read_text(encoding="utf-8"))
    narration=re.sub(r"\s+"," ",str(d.get("narration","")).strip())
    if not 28<=len(narration.split())<=40 or not 5<=len(d.get("scenes",[]))<=6:
        raise ValueError("Roteiro precisa ter 32–40 palavras e entre 6 e 9 cenas relevantes.")
    narration = narration.rstrip(" .!?") + ". INFINITY LAB IA! Até a próxima aventura!"
    return {"title":str(d.get("title","INFINITY LAB"))[:80],"narration":narration,"scenes":d["scenes"]}


PIXABAY_API_URL = "https://pixabay.com/api/videos/"
USED_PIXABAY_IDS = set()
USED_PIXABAY_URLS = set()
PIXABAY_CACHE_FILE = Path(".pixabay_cache.json")
try:
    _cache_data = json.loads(PIXABAY_CACHE_FILE.read_text(encoding="utf-8"))
except (OSError, ValueError):
    _cache_data = {}
PIXABAY_CACHE = {
    key: value.get("hits", [])
    for key, value in _cache_data.items()
    if isinstance(value, dict) and time.time() - float(value.get("saved_at", 0)) < 86400
}

def search_pixabay_videos(query):
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("PIXABAY_API_KEY não configurada nos Secrets do GitHub.")
    query = re.sub(r"\s+", " ", str(query)).strip()[:100]
    if query in PIXABAY_CACHE:
        return PIXABAY_CACHE[query]
    params = {"key": api_key, "q": query, "per_page": 40, "safesearch": "true", "video_type": "film", "order": "popular"}
    try:
        response = S.get(PIXABAY_API_URL, params=params, timeout=(15, 45))
        if response.status_code == 429:
            raise RuntimeError("Limite temporário da API Pixabay atingido.")
        response.raise_for_status()
        data = response.json()
        if not isinstance(data.get("hits"), list):
            raise RuntimeError("Resposta inválida da API Pixabay.")
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "desconhecido"
        raise RuntimeError(f"API Pixabay respondeu com HTTP {status}; verifique chave e acesso.") from None
    except requests.RequestException:
        raise RuntimeError("Não foi possível conectar à API Pixabay.") from None
    PIXABAY_CACHE[query] = data["hits"]
    _cache_data[query] = {"saved_at": time.time(), "hits": data["hits"]}
    PIXABAY_CACHE_FILE.write_text(json.dumps(_cache_data, ensure_ascii=False), encoding="utf-8")
    return data["hits"]

def get_media(scene, i, title):
    query = str(scene.get("video_query") or scene.get("visual") or title)
    core = terms(query) - {"video", "footage", "film", "scene", "real", "shot", "closeup", "close", "macro", "beautiful", "cinematic", "view", "sunlight", "holding", "child", "children", "slow", "motion", "camera", "wide", "colorful", "studio", "light"}
    if len(core) < 2:
        raise RuntimeError(f"Cena {i}: consulta visual pouco específica: {query}")
    ordered = sorted(core, key=lambda x: (len(x) < 4, x), reverse=True)
    # Busca progressiva: consulta original, combinações e termos distintivos.
    # Um único termo específico (ex.: chameleon) pode ser suficiente quando
    # o acervo não indexa detalhes como "eye" nas tags.
    queries = list(dict.fromkeys(
        [query[:100], " ".join(ordered[:3]), " ".join(ordered[:2])] +
        [term for term in ordered if len(term) >= 6]
    ))
    candidates = {}
    for search_query in queries:
        for hit in search_pixabay_videos(search_query):
            vid = str(hit.get("id", ""))
            if not vid or vid in USED_PIXABAY_IDS: continue
            tags = terms(hit.get("tags", ""))
            matches = tags & core
            distinctive = {term for term in core if len(term) >= 6}
            if not matches or not (matches & distinctive): continue
            score = 10 * len(matches) + min(int(hit.get("views", 0) or 0), 1000000) / 1000000
            if vid not in candidates or score > candidates[vid][0]:
                candidates[vid] = (score, hit)
    for score, hit in sorted(candidates.values(), key=lambda x: x[0], reverse=True)[:20]:
        renditions = hit.get("videos") or {}
        rendition = renditions.get("medium") or renditions.get("small") or renditions.get("tiny")
        if not rendition or not rendition.get("url"): continue
        url = rendition["url"]; parsed = urlparse(url)
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith("pixabay.com"): continue
        try: size = int(rendition.get("size", 0) or 0)
        except (TypeError, ValueError): size = 0
        if size > 90000000: continue
        path = download(url, AS / f"source_{i}.mp4", max_bytes=90000000)
        credit = {"title": str(hit.get("tags", query))[:180], "author": str(hit.get("user", "Criador Pixabay")),
                  "license": "Pixabay Content License", "url": str(hit.get("pageURL", "https://pixabay.com/")), "type": "video"}
        USED_PIXABAY_IDS.add(vid)
        print(f"Cena {i}: vídeo Pixabay correspondente ({len(terms(hit.get('tags','')) & core)} termos).")
        return path, credit
    raise RuntimeError(f"Cena {i}: Pixabay não encontrou filmagem relevante: {query}. Renderização interrompida.")

def video_clip(src,i,seconds):
    out=AS/f"clip_{i}.mp4"; dur=duration(src); start=max(0,min(dur-seconds,dur*.15))
    frames=max(1,int(round(seconds*FPS)))
    # Movimento de câmera digital muito sutil alternado, com acabamento cinematográfico.
    if i % 2:
        motion="zoompan=z='min(zoom+0.00065,1.045)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    else:
        motion="zoompan=z='max(1.0,1.045-on*0.00065)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    vf=f"scale=1200:2134:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,{motion}:d={frames}:s=1080x1920:fps=30,eq=contrast=1.10:saturation=1.20:brightness=0.01,unsharp=5:5:0.35,fade=t=in:st=0:d=0.16,fade=t=out:st={max(0,seconds-0.16):.3f}:d=0.16,format=yuv420p"
    run(["ffmpeg","-y","-ss",str(start),"-stream_loop","-1","-i",str(src),"-t",str(seconds),"-vf",vf,"-an","-c:v","libx264","-preset","veryfast","-crf","21",str(out)])
    return out

def voice(text):
    # Kokoro-82M: TTS aberto, voz masculina pt-BR, executado localmente em CPU.
    import soundfile as sf
    from kokoro import KPipeline
    p=AS/"voice.wav"
    pipeline=KPipeline(lang_code="p")
    chunks=[]
    # Frases em blocos separados: pausas naturais e pequenas variações de ritmo.
    sentences=[s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    for sentence in sentences:
        speed = 1.12 if sentence.endswith("!") else (1.09 if sentence.endswith("?") else 1.06)
        parts=[]
        for _, _, audio in pipeline(sentence, voice="pm_alex", speed=speed):
            parts.append(np.asarray(audio, dtype=np.float32))
        if parts:
            chunks.append(np.concatenate(parts))
            pause=0.38 if sentence.endswith(("?","!")) else 0.24
            chunks.append(np.zeros(int(24000*pause),dtype=np.float32))
    if not chunks: raise RuntimeError("Kokoro não gerou áudio.")
    audio=np.concatenate(chunks)
    sf.write(str(p), audio, 24000, subtype="PCM_16")
    if not p.exists() or p.stat().st_size<30000: raise RuntimeError("A narração Kokoro não foi gerada corretamente.")
    return p

def music():
    sr=44100; t=np.arange(sr*DURATION,dtype=np.float32)/sr; y=np.zeros_like(t)
    chords=[(110,164.81,220),(98,146.83,196),(130.81,196,261.63),(87.31,130.81,174.61)]
    for k,ch in enumerate(chords):
        m=(t>=k*5.0)&(t<(k+1)*7.5); x=t[m]-k*5.0
        env=np.minimum(1,x/.8)*np.minimum(1,(5.0-x)/1.0)
        for j,f in enumerate(ch): y[m]+=.018/(j+1)*(np.sin(2*np.pi*f*x)+.2*np.sin(4*np.pi*f*x))*env
    # Pulso de aventura crescente, notas brilhantes e impactos suaves nas viradas.
    for b in np.arange(0,30,.5):
        p=int(b*sr); n=min(int(.22*sr),len(t)-p); x=np.arange(n)/sr
        strength=.65+.35*(b/DURATION)
        y[p:p+n]+=.050*strength*np.sin(2*np.pi*(55 if b%1==0 else 105)*x)*np.exp(-x*19)
    for b in np.arange(.25,30,.5):
        p=int(b*sr); n=min(int(.12*sr),len(t)-p); x=np.arange(n)/sr
        y[p:p+n]+=.012*np.sin(2*np.pi*(660+((int(b*2)%4)*110))*x)*np.exp(-x*28)
    # Crescendo final para dar sensação de conquista, sem competir com a voz.
    y*=np.linspace(.72,1.18,len(y),dtype=np.float32)
    rng=np.random.default_rng(7); noise=rng.normal(0,1,len(t)).astype(np.float32)
    y+=np.convolve(noise,np.ones(180,dtype=np.float32)/180,mode="same")*.006
    y*=np.minimum(1,t/1.0)*np.minimum(1,(DURATION-t)/1.0)
    y=y/max(.001,float(np.max(np.abs(y))))*.20
    stereo=np.stack([y,np.roll(y,130)],axis=1); path=AS/"music.wav"
    with wave.open(str(path),"wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr); w.writeframes((stereo*32767).astype("<i2").tobytes())
    return path

def subtitles(title,text,seconds):
    # Legendas limpas: blocos curtos, no máximo duas linhas, sem karaokê palavra por palavra.
    sentences=[x.strip() for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]
    chunks=[]
    for sentence in sentences:
        words=sentence.split()
        while words:
            take=min(5,len(words))
            if len(words)>take and take>2 and words[take-1].lower().strip(",;:") in {"de","da","do","e","a","o","em","com","que","para"}:
                take-=1
            chunks.append(words[:take]); words=words[take:]
    weights=[max(1,sum(len(w.strip(".,!?;:")) for w in g)) for g in chunks]
    total=sum(weights) or 1
    def ts(v):
        cs=int(round((v-int(v))*100)); n=int(v)
        if cs>=100: n+=1; cs=0
        return f"0:{n//60:02d}:{n%60:02d}.{cs:02d}"
    lines=["[Script Info]","ScriptType: v4.00+","PlayResX: 1080","PlayResY: 1920","WrapStyle: 2","ScaledBorderAndShadow: yes","","[V4+ Styles]","Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding","Style: Default,Arial,58,&H00FFFFFF,&H00FFFFFF,&H00101420,&HE6000000,-1,0,0,0,100,100,0,0,1,5,1,2,90,90,255,1","Style: Brand,Arial,32,&H00FFFFFF,&H00FFFFFF,&H00101420,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,8,55,55,90,1","Style: Hook,Arial,66,&H0000E8FF,&H0000E8FF,&H00101420,&HE6000000,-1,0,0,0,100,100,0,0,1,5,2,8,70,70,190,1","","[Events]","Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text","Dialogue: 0,0:00:00.00,0:00:20.00,Brand,,0,0,0,,INFINITY LAB IA",f"Dialogue: 1,0:00:00.00,0:00:02.10,Hook,,0,0,0,,{title}"]
    cur=0.0
    for group,weight in zip(chunks,weights):
        dur=seconds*weight/total; end=min(seconds,cur+dur)
        split=max(1,(len(group)+1)//2)
        txt=" ".join(group[:split])
        if len(group)>split: txt+="\\N"+" ".join(group[split:])
        lines.append(f"Dialogue: 2,{ts(cur)},{ts(end)},Default,,0,0,0,,{{\\fad(100,100)}}{txt}")
        cur=end
    p=AS/"captions.ass"; p.write_text("\n".join(lines),encoding="utf-8"); return p


def main():
    d=content(); clips=[]; credits=[]; scene_seconds=DURATION/len(d["scenes"])
    for i,scene in enumerate(d["scenes"],1):
        src,c=get_media(scene,i,d["title"])
        credits.append(f"{i}. {c['title']} | {c['author']} | {c['license']} | {c['url']}")
        clips.append(video_clip(src,i,scene_seconds))
    print(f"Fontes visuais obtidas: {len(clips)} filmagens Pixabay.")
    lst=AS/"concat.txt"; lst.write_text("".join(f"file '{p.resolve()}'\n" for p in clips),encoding="utf-8")
    visual=AS/"visual.mp4"; run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(lst),"-c:v","libx264","-preset","veryfast","-crf","21","-pix_fmt","yuv420p",str(visual)])
    v=voice(d["narration"]); vd=duration(v)
    # Preserva a velocidade natural da voz; acelera somente se ultrapassar a duração do vídeo.
    if vd > 19.5:
        tempo=min(2.0, vd/18.8)
        stretched=AS/"voice_adjusted.wav"
        run(["ffmpeg","-y","-i",str(v),"-filter:a",f"atempo={tempo:.4f}",str(stretched)])
        stretched.replace(v)
        vd=duration(v)
    if vd < 8.0:
        raise RuntimeError(f"Narração curta demais ({vd:.1f}s); revise o roteiro antes de renderizar.")
    m=music(); ass=subtitles(d["title"],d["narration"],min(vd,DURATION))
    final=OUT/"infinity-lab-20s.mp4"
    run(["ffmpeg","-y","-i",str(visual),"-i",str(v),"-i",str(m),"-filter_complex",f"[0:v]subtitles={ass.as_posix()}:fontsdir=/usr/share/fonts/truetype/dejavu[v];[1:a]apad,atrim=0:20,volume=1[voice];[2:a]volume=.18[music];[voice][music]amix=inputs=2:duration=first,loudnorm=I=-16:TP=-1.5:LRA=11[a]","-map","[v]","-map","[a]","-t","20","-r","30","-c:v","libx264","-preset","veryfast","-crf","21","-c:a","aac","-b:a","192k","-movflags","+faststart",str(final)])
    if abs(duration(final)-DURATION)>.25: raise RuntimeError("Duração final inválida.")
    report=d["title"]+"\n\nNARRAÇÃO\n"+d["narration"]+f"\n\nFILMAGENS PIXABAY: {len(clips)}\n\nCRÉDITOS\n"+"\n".join(credits)+"\n\nTrilha original procedural; narração Kokoro-82M, voz masculina pt-BR sintética.\n"
    (OUT/"roteiro-e-creditos.txt").write_text(report,encoding="utf-8")
    print(f"VALIDADO: 20s, 1080x1920, {len(clips)} cenas com filmagens Pixabay, voz neural pt-BR, legendas dinâmicas.")

if __name__=="__main__": main()

