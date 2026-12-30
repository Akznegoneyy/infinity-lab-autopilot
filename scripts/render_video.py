import json, re, subprocess, wave, unicodedata
from pathlib import Path
from urllib.parse import quote, urlparse
import numpy as np
import requests

OUT=Path("output"); AS=OUT/"assets"
OUT.mkdir(exist_ok=True); AS.mkdir(exist_ok=True)
S=requests.Session(); S.headers.update({"User-Agent":"InfinityLabAutopilot/2.0 (video workflow)"})
W,H,FPS,SCENE=1080,1920,30,6  # 30 segundos, 5 cenas verticais, mídia verificada

def terms(text):
    # Normaliza termos para comparar consultas e metadados do Internet Archive.
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    tokens = re.findall(r"[a-z0-9]{3,}", text)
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
    if not 48<=len(narration.split())<=82 or not 3<=len(d.get("scenes",[]))<=8:
        raise ValueError("Roteiro precisa ter 48–82 palavras e entre 3 e 8 cenas relevantes.")
    return {"title":str(d.get("title","INFINITY LAB"))[:80],"narration":narration,"scenes":d["scenes"]}

def search_archive_video(query):
    params = {
        "q": query,
        "fl[]": ["identifier","title","description","licenseurl","creator","subject","collection"],
        "rows": 100, "page": 1, "output": "json"
    }
    r = S.get("https://archive.org/advancedsearch.php", params=params, timeout=45)
    r.raise_for_status()
    return r.json().get("response", {}).get("docs", [])

def archive_media(item, i, query_terms):
    ident = item.get("identifier", "")
    if not ident: return None
    license_url = str(item.get("licenseurl", "")).lower()
    if not any(x in license_url for x in ("creativecommons.org/licenses/", "creativecommons.org/publicdomain/")):
        return None
    metadata_url = f"https://archive.org/metadata/{quote(ident, safe='')}"
    meta = S.get(metadata_url, timeout=45)
    meta.raise_for_status()
    record = meta.json()
    actual_license = str(record.get("metadata", {}).get("licenseurl", license_url)).lower()
    if not any(x in actual_license for x in ("creativecommons.org/licenses/", "creativecommons.org/publicdomain/")):
        return None
    candidates = []
    for file in record.get("files", []):
        name = str(file.get("name", ""))
        if Path(name).suffix.lower() not in {".mp4", ".webm", ".mov", ".m4v", ".ogv"}: continue
        if file.get("source") == "metadata": continue
        try: size = int(file.get("size", 0) or 0)
        except (TypeError, ValueError): size = 0
        if size and size > 90000000: continue
        candidates.append(file)
    if not candidates: return None
    candidates.sort(key=lambda x: (
        Path(x["name"]).suffix.lower() != ".mp4",
        int(x.get("size", 0) or 0) == 0,
        int(x.get("size", 0) or 0)
    ))
    file = candidates[0]
    url = f"https://archive.org/download/{quote(ident, safe='')}/{quote(file['name'], safe='/')}"
    path = download(url, AS / f"source_{i}{Path(file['name']).suffix.lower()}")
    title = str(item.get("title", ident))
    creator = str(item.get("creator", "Autor indicado no Internet Archive"))
    return path, {"title": title, "author": creator, "license": actual_license, "url": f"https://archive.org/details/{quote(ident, safe='')}", "type": "video"}

USED_IDENTIFIERS = set()

def get_media(scene,i,title):
    q = str(scene.get("video_query") or scene.get("visual") or title)
    # A consulta específica em inglês define os conceitos obrigatórios.
    # A descrição em português é contexto, não evidência de correspondência.
    base_terms = terms(q)
    if len(base_terms) < 2:
        raise RuntimeError(f"Cena {i}: consulta visual pouco específica: {q}")
    # Sinônimos ampliam a pesquisa, mas não são aceitos como prova temática.
    aliases = {
        "silica": {"quartz", "mineral"}, "quartz": {"mineral", "crystal", "geology"},
        "grain": {"grains", "particle", "sediment"}, "grains": {"grain", "particle", "sediment"},
        "sand": {"sediment", "grain", "grains"}, "dune": {"dunes", "desert"},
        "dunes": {"dune", "desert"}, "beach": {"coast", "shoreline", "seaside"},
        "desert": {"sahara", "arid"}, "melting": {"molten", "smelting"},
        "heat": {"furnace", "fire"}, "volcano": {"lava", "eruption"},
        "volcanic": {"lava", "eruption"}, "crystal": {"mineral", "quartz"},
        "ice": {"frozen", "glacier"}, "robot": {"robotics"},
        "solar": {"sunlight", "photovoltaic"}, "ocean": {"sea", "underwater"},
        "whale": {"cetacean", "marine"}, "octopus": {"cephalopod"},
        "glassblowing": {"glassblower", "blown"}, "glassblower": {"glassblowing", "blown"},
        "workshop": {"studio"}, "crafting": {"craft", "handmade"},
        "molten": {"melted"}, "furnace": {"kiln"}, "blowing": {"blown"},
        "artisan": {"craft", "handmade"}
    }
    expanded_terms = set(base_terms)
    for word in list(base_terms):
        expanded_terms.update(aliases.get(word, set()))
    words = sorted(expanded_terms, key=lambda x: (len(x) < 4, x), reverse=True)[:8]
    safe = [re.sub(r"[^a-z0-9_-]", "", w) for w in words]
    safe = [w for w in safe if w]
    if len(safe) < 2: raise RuntimeError(f"Cena {i}: consulta de pesquisa inválida.")
    query_terms = set(base_terms)
    # Busca em camadas: consulta original, combinação temática e sinônimos controlados.
    any_terms = " OR ".join(safe)
    fields = f"(title:({any_terms}) OR description:({any_terms}) OR subject:({any_terms}))"
    license_filter = "(licenseurl:*creativecommons.org/licenses/* OR licenseurl:*creativecommons.org/publicdomain/*)"
    # Busca em etapas: consultas amplas e depois cada conceito individual.
    # Isso evita perder acervos relevantes por uma combinação AND excessivamente restritiva.
    queries = [
        f"mediatype:movies AND {license_filter} AND {fields}",
        f"mediatype:movies AND licenseurl:*publicdomain* AND {fields}",
        f"mediatype:movies AND licenseurl:*creativecommons.org* AND {fields}"
    ]
    for word in safe:
        queries.append(
            f"mediatype:movies AND {license_filter} AND "
            f"(title:({word}) OR subject:({word}) OR description:({word}))"
        )
    # Consultas por pares priorizam os conceitos mais concretos, sem travar a busca.
    core = sorted(base_terms, key=lambda x: (len(x) < 4, x), reverse=True)[:2]
    if len(core) == 2:
        pair = " AND ".join(f"(title:({w}) OR subject:({w}) OR description:({w}))" for w in core)
        queries.append(f"mediatype:movies AND {license_filter} AND {pair}")
    candidates = {}
    for search_query in queries:
        try: items = search_archive_video(search_query)
        except Exception as e:
            print(f"Busca no Internet Archive falhou: {e}")
            continue
        for item in items:
            ident = item.get("identifier", "")
            if not ident or ident in USED_IDENTIFIERS: continue
            title_text = str(item.get("title", ""))
            desc = str(item.get("description", ""))[:2500]
            subjects = item.get("subject", [])
            if isinstance(subjects, str): subjects = [subjects]
            subject_text = " ".join(map(str, subjects))
            title_terms = terms(title_text)
            subject_terms = terms(subject_text)
            desc_terms = terms(desc)
            all_terms = title_terms | subject_terms | desc_terms
            # Aliases servem apenas para ampliar a pesquisa; nunca provam relevância.
            # A validação usa exclusivamente os conceitos presentes na consulta original.
            generic_visual = {"shot","macro","closeup","close","up","footage","video","view","beautiful","cinematic","detail"}
            core_terms = base_terms - generic_visual
            if len(core_terms) < 2:
                core_terms = base_terms
            # Só o título pode confirmar a identidade principal do vídeo.
            # Assuntos e descrições do acervo frequentemente contêm palavras genéricas.
            primary_hits = title_terms & core_terms
            if len(primary_hits) < 2:
                continue
            # Exclui gravações de tela, jogos, trailers e créditos.
            bad = terms(title_text)
            if ({"screen","recording"}.issubset(bad) or
                {"end","credits"}.issubset(bad) or
                {"closing","credits"}.issubset(bad) or
                {"gameplay"}.issubset(bad) or
                {"trailer"}.issubset(bad)):
                continue
            score = 8 * len(title_terms & core_terms) + len(subject_terms & core_terms)
            previous = candidates.get(ident)
            if previous is None or score > previous[0]:
                candidates[ident] = (score, item)
    ranked = sorted(candidates.values(), key=lambda x: x[0], reverse=True)
    for score, item in ranked[:30]:
        try:
            result = archive_media(item, i, query_terms)
            if result:
                USED_IDENTIFIERS.add(item.get("identifier", ""))
                print(f"Cena {i}: filmagem licenciada e relevante (score {score}) — {result[1]['title']}")
                return result
        except Exception as e:
            print(f"Vídeo do Internet Archive ignorado: {e}")
    image = search_commons_image(q, scene.get("visual", ""), i)
    if image:
        path, credit, media_type = image
        print(f"Cena {i}: fallback para imagem licenciada com movimento — {credit['title']}")
        return path, credit, media_type
    raise RuntimeError(f"Cena {i}: nenhuma mídia licenciada com correspondência temática suficiente. Consulta: {q}. Exportação cancelada para impedir cenas aleatórias ou repetidas.")

def search_commons_image(query, visual, i):
    """Busca imagens CC/PD no Commons usando título e metadados descritivos."""
    # A busca pode usar descrições adicionais, mas a aprovação exige termos
    # explícitos da consulta em inglês; texto genérico da descrição não basta.
    qterms = terms(query)
    if len(qterms) < 2: return None
    distinctive_animals = {"crow","raven","octopus","elephant","dolphin","whale","penguin","hummingbird","flamingo","giraffe","zebra","kangaroo","koala","panda","tiger","lion","wolf","fox","eagle","owl","parrot","turtle","shark","crocodile","frog","butterfly","bee","bat","sloth"}
    generic = {"blowing","wind","close","up","macro","beautiful","cinematic","view","hitting"}
    # Sinônimos para busca e validação de cenas de vidro; não aceitar imagens genéricas.
    semantic_aliases = {
        "molten": {"melted","liquid","hot"},
        "glass": {"glassblowing","glassblower","glassmaking","glasswork"},
        "glowing": {"hot","heated","fire","flame"},
        "furnace": {"kiln","forge","oven"},
        "factory": {"workshop","industrial","manufacturing"}
    }
    core = [w for w in sorted(qterms, key=lambda x:(len(x)<4,x), reverse=True) if w not in generic]
    if not core: core = sorted(qterms)
    queries = []
    for count in (4, 2, 1):
        phrase = " ".join(core[:count])
        if phrase and phrase not in queries: queries.append(phrase)
    # Consultas próprias para oficinas de vidro: a busca por todos os termos
    # juntos costuma perder vídeos e fotografias catalogados apenas como
    # "glassblowing" ou "glass making".
    if "glass" in qterms:
        for phrase in ("glassblowing", "glass blowing", "glass making", "glass furnace", "glass workshop"):
            if phrase not in queries: queries.append(phrase)
    pages_by_title = {}
    for phrase in queries:
        params = {"action":"query","format":"json","generator":"search",
            "gsrsearch":"filetype:bitmap " + phrase,"gsrnamespace":6,"gsrlimit":70,
            "prop":"imageinfo","iiprop":"url|extmetadata","iiurlwidth":1800}
        try:
            response = S.get("https://commons.wikimedia.org/w/api.php",params=params,timeout=45)
            response.raise_for_status()
            pages_by_title.update(response.json().get("query",{}).get("pages",{}))
        except Exception as exc:
            print(f"Busca Wikimedia Commons ({phrase}) falhou: {exc}")
    ranked = []
    for page in pages_by_title.values():
        title = str(page.get("title",""))
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata",{})
        lname = str(meta.get("LicenseShortName",{}).get("value",""))
        lurl = str(meta.get("LicenseUrl",{}).get("value",""))
        if not ("CC" in lname.upper() or "PUBLIC DOMAIN" in lname.upper() or "CC0" in lname.upper()):
            continue
        desc = str(meta.get("ImageDescription",{}).get("value",""))
        plain_desc = re.sub(r"<[^>]+>", " ", desc)
        title_terms, desc_terms = terms(title), terms(plain_desc)
        expanded_core = set(core)
        for word in core:
            expanded_core.update(semantic_aliases.get(word, set()))
        matched_title, matched_desc = title_terms & expanded_core, desc_terms & expanded_core
        # Exigir pelo menos dois conceitos distintos, com glass obrigatório
        # quando a cena trata de vidro; aliases não substituem o objeto principal.
        primary_ok = ("glass" in qterms and bool(title_terms & {"glass","glassblowing","glassblower","glassmaking","glasswork"}))
        required_hits = 1 if (set(core) & distinctive_animals) or primary_ok else 2
        if len(matched_title) < required_hits: continue
        if "glass" in qterms and not primary_ok: continue
        score = 7*len(matched_title) + len(matched_desc)
        url = info.get("thumburl") or info.get("url")
        if url: ranked.append((score,title,info,lname,lurl,url,meta))
    ranked.sort(key=lambda x:x[0], reverse=True)
    for _, title, info, lname, lurl, url, meta in ranked[:20]:
        try:
            suffix = Path(urlparse(url).path).suffix.lower()
            if suffix not in {".jpg",".jpeg",".png",".webp"}: suffix = ".jpg"
            path = download(url, AS/f"source_{i}{suffix}", max_bytes=25000000)
            author = str(meta.get("Artist",{}).get("value","Autor Wikimedia Commons"))
            author = re.sub(r"<[^>]+>", " ", author).strip()
            page_url = str(info.get("descriptionurl","https://commons.wikimedia.org/wiki/"+quote(title.replace(" ","_"))))
            return path, {"title":title,"author":author,"license":lname+" "+lurl,"url":page_url,"type":"image"}, "image"
        except Exception as exc:
            print(f"Imagem Commons ignorada: {exc}")
    return None

def video_clip(src,i,seconds):
    out=AS/f"clip_{i}.mp4"; dur=duration(src); start=max(0,min(dur-seconds,dur*.15))
    run(["ffmpeg","-y","-ss",str(start),"-stream_loop","-1","-i",str(src),"-t",str(seconds),"-vf","scale=1200:2134:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,eq=contrast=1.08:saturation=1.16,unsharp=5:5:0.3,format=yuv420p","-an","-c:v","libx264","-preset","veryfast","-crf","21",str(out)])
    return out

def image_clip(src,i,seconds):
    out=AS/f"clip_{i}.mp4"; frames=int(round(seconds*FPS))
    run(["ffmpeg","-y","-loop","1","-i",str(src),"-t",str(seconds),"-vf",f"scale=1200:2134:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.0012,1.10)':d={frames}:s=1080x1920:fps=30,eq=contrast=1.08:saturation=1.18,format=yuv420p","-an","-r","30","-c:v","libx264","-preset","veryfast","-crf","22",str(out)])
    return out

def voice(text):
    # Kokoro-82M: TTS aberto, voz masculina pt-BR, executado localmente em CPU.
    import soundfile as sf
    from kokoro import KPipeline
    p=AS/"voice.wav"
    pipeline=KPipeline(lang_code="p")
    chunks=[]
    for _, _, audio in pipeline(text, voice="pm_santa", speed=1.0):
        chunks.append(np.asarray(audio, dtype=np.float32))
    if not chunks: raise RuntimeError("Kokoro não gerou áudio.")
    audio=np.concatenate(chunks)
    sf.write(str(p), audio, 24000, subtype="PCM_16")
    if not p.exists() or p.stat().st_size<30000: raise RuntimeError("A narração Kokoro não foi gerada corretamente.")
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
    d=content(); clips=[]; credits=[]; nvideo=0; nimage=0
    scene_seconds=30.0/len(d["scenes"])
    for i,scene in enumerate(d["scenes"],1):
        result=get_media(scene,i,d["title"]); src,c=result[0],result[1]
        media_type=result[2] if len(result)>2 else "video"
        credits.append(f"{i}. [{media_type}] {c['title']} | {c['author']} | {c['license']} | {c['url']}")
        if media_type=="image": nimage+=1; clips.append(image_clip(src,i,scene_seconds))
        else: nvideo+=1; clips.append(video_clip(src,i,scene_seconds))
    print(f"Fontes visuais obtidas: {nvideo} filmagens + {nimage} imagens licenciadas, em {len(clips)} cenas.")
    lst=AS/"concat.txt"; lst.write_text("".join(f"file '{p.resolve()}'\n" for p in clips),encoding="utf-8")
    visual=AS/"visual.mp4"; run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(lst),"-c:v","libx264","-preset","veryfast","-crf","21","-pix_fmt","yuv420p",str(visual)])
    v=voice(d["narration"]); vd=duration(v); m=music(); ass=subtitles(d["title"],d["narration"],vd)
    final=OUT/"infinity-lab-30s.mp4"
    run(["ffmpeg","-y","-i",str(visual),"-i",str(v),"-i",str(m),"-filter_complex",f"[0:v]subtitles={ass.as_posix()}:fontsdir=/usr/share/fonts/truetype/dejavu[v];[1:a]apad,atrim=0:30,volume=1[voice];[2:a]volume=.18[music];[voice][music]amix=inputs=2:duration=first,loudnorm=I=-16:TP=-1.5:LRA=11[a]","-map","[v]","-map","[a]","-t","30","-r","30","-c:v","libx264","-preset","veryfast","-crf","21","-c:a","aac","-b:a","192k","-movflags","+faststart",str(final)])
    if abs(duration(final)-30)>.25: raise RuntimeError("Duração final inválida.")
    (OUT/"roteiro-e-creditos.txt").write_text(d["title"]+"\n\nNARRAÇÃO\n"+d["narration"]+f"\n\nFILMAGENS REAIS: {nvideo} | IMAGENS ANIMADAS: {nimage} | CENAS: {len(clips)}\n\nCRÉDITOS\n"+"\n".join(credits)+"\n\nTrilha original procedural; narração Kokoro-82M, voz masculina pt-BR sintética.\n",encoding="utf-8")
    print(f"VALIDADO: 30s, 1080x1920, {len(clips)} cenas ({nvideo} filmagens + {nimage} imagens licenciadas), voz neural pt-BR, legendas dinâmicas.")
if __name__=="__main__": main()

