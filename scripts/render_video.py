import json, os, re, subprocess, textwrap, time
from pathlib import Path
from urllib.parse import quote
import requests
from PIL import Image, ImageDraw, ImageFont, ImageEnhance

ROOT = Path(".")
OUT = ROOT / "output"
ASSETS = OUT / "assets"
OUT.mkdir(exist_ok=True)
ASSETS.mkdir(exist_ok=True)
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "InfinityLabAutopilot/1.0 (educational video workflow)"})

def run(cmd):
    subprocess.run(cmd, check=True)

def load_content():
    raw = json.loads(Path("content.json").read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "candidates" in raw:
        parts = raw["candidates"][0]["content"]["parts"]
        raw = json.loads("".join(p.get("text", "") for p in parts))
    if not isinstance(raw, dict):
        raise ValueError("A resposta do Gemini não é um objeto JSON.")
    narration = re.sub(r"\s+", " ", str(raw.get("narration", "")).strip())
    scenes = raw.get("scenes", [])
    if len(narration.split()) < 35 or len(scenes) < 5:
        raise ValueError("Roteiro incompleto: são necessários 35+ palavras e 5 cenas.")
    return {
        "title": str(raw.get("title", "INFINITY LAB")).strip()[:100],
        "narration": narration,
        "scenes": scenes[:5]
    }

def find_image(query, idx):
    params = {
        "action": "query", "generator": "search", "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6, "gsrlimit": 8, "prop": "imageinfo",
        "iiprop": "url|extmetadata", "iiurlwidth": 1600, "format": "json"
    }
    try:
        data = SESSION.get("https://commons.wikimedia.org/w/api.php", params=params, timeout=25).json()
        pages = (data.get("query", {}).get("pages", {}) or {}).values()
        for page in pages:
            info = (page.get("imageinfo") or [{}])[0]
            url = info.get("thumburl") or info.get("url")
            if not url or not url.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp")):
                continue
            try:
                r = SESSION.get(url, timeout=35)
                r.raise_for_status()
                path = ASSETS / f"scene_{idx}.jpg"
                from io import BytesIO
                im = Image.open(BytesIO(r.content)).convert("RGB")
                im.save(path, quality=92)
                meta = info.get("extmetadata", {})
                artist = re.sub("<[^>]+>", "", meta.get("Artist", {}).get("value", "Autor não identificado"))
                license_name = re.sub("<[^>]+>", "", meta.get("LicenseShortName", {}).get("value", "Licença indicada na página"))
                page_url = page.get("canonicalurl") or info.get("descriptionurl", "")
                return path, f"{page.get('title','Imagem')}; {artist}; {license_name}; {page_url}"
            except Exception:
                continue
    except Exception as e:
        print(f"Busca de imagem falhou para cena {idx}: {e}")
    return None, "Imagem não obtida; fundo gráfico original gerado pelo projeto."

def font(size, bold=False):
    choices = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"
    ]
    for p in choices:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def make_frame(src, caption, idx):
    W, H = 1080, 1920
    if src:
        im = Image.open(src).convert("RGB")
        ratio = max(W / im.width, H / im.height)
        im = im.resize((int(im.width*ratio), int(im.height*ratio)))
        x = (im.width-W)//2; y = (im.height-H)//2
        im = im.crop((x,y,x+W,y+H))
        im = ImageEnhance.Brightness(im).enhance(0.68)
    else:
        im = Image.new("RGB", (W,H), (10+idx*5, 14, 35+idx*8))
        d = ImageDraw.Draw(im)
        for y in range(H):
            c = int(20 + 45*y/H)
            d.line((0,y,W,y), fill=(8, c//2, c))
        for k in range(12):
            x = (idx*173+k*97)%W; y=(k*211+idx*83)%H
            d.ellipse((x-70,y-70,x+70,y+70), outline=(50,90,150), width=3)
    draw = ImageDraw.Draw(im, "RGBA")
    draw.rectangle((55, 1400, 1025, 1775), fill=(3, 7, 17, 190))
    lines = textwrap.wrap(str(caption), width=28)[:4]
    f = font(55, True)
    y = 1460
    for line in lines:
        draw.text((90,y), line, font=f, fill=(255,255,255,255), stroke_width=2, stroke_fill=(0,0,0,210))
        y += 76
    draw.text((65, 90), "INFINITY LAB IA", font=font(32, True), fill=(230,240,255,230))
    path = ASSETS / f"frame_{idx}.jpg"
    im.save(path, quality=93)
    return path

def main():
    data = load_content()
    credits = []
    clips = []
    words = data["narration"].split()
    chunks = [" ".join(words[j*len(words)//5:(j+1)*len(words)//5]) for j in range(5)]
    for i, scene in enumerate(data["scenes"], 1):
        query = str(scene.get("image_query", scene.get("visual", data["title"])))
        caption = chunks[i-1] or str(scene.get("caption", data["title"]))
        src, credit = find_image(query, i)
        credits.append(f"{i}. {credit}")
        frame = make_frame(src, caption, i)
        clip = ASSETS / f"clip_{i}.mp4"
        run(["ffmpeg","-y","-i",str(frame),"-frames:v","180",
             "-vf","zoompan=z='min(zoom+0.0009,1.06)':d=180:s=1080x1920:fps=30,format=yuv420p",
             "-an","-c:v","libx264","-preset","ultrafast","-crf","24",str(clip)])
        clips.append(clip)
    concat = ASSETS / "concat.txt"
    concat.write_text("".join(f"file '{p.resolve()}'\n" for p in clips), encoding="utf-8")
    run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat),"-c","copy",str(ASSETS/"visual.mp4")])
    narration = data["narration"]
    Path("narration.txt").write_text(narration, encoding="utf-8")
    run(["espeak-ng","-v","pt-br","-s","158","-p","42","-a","170","-f","narration.txt","-w",str(ASSETS/"voice.wav")])
    # Background bed is synthesized locally; no copyrighted music is downloaded.
    run(["ffmpeg","-y","-f","lavfi","-i","sine=frequency=110:sample_rate=44100:duration=30",
         "-f","lavfi","-i","sine=frequency=164.81:sample_rate=44100:duration=30",
         "-filter_complex","[0:a]volume=0.025[a0];[1:a]volume=0.012[a1];[a0][a1]amix=inputs=2:duration=longest,afade=t=in:st=0:d=2,afade=t=out:st=26:d=4",
         "-c:a","aac","-b:a","128k",str(ASSETS/"bed.m4a")])
    run(["ffmpeg","-y","-i",str(ASSETS/"visual.mp4"),"-i",str(ASSETS/"voice.wav"),"-i",str(ASSETS/"bed.m4a"),
         "-filter_complex","[1:a]apad,atrim=0:30,volume=1.0[v];[2:a]volume=0.35[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[a]",
         "-map","0:v:0","-map","[a]","-t","30","-c:v","copy","-c:a","aac","-b:a","160k","-movflags","+faststart",
         str(OUT/"infinity-lab-30s.mp4")])
    (OUT/"roteiro-e-creditos.txt").write_text(
        f"{data['title']}\n\nNARRAÇÃO\n{narration}\n\nCRÉDITOS DAS IMAGENS\n" + "\n".join(credits) +
        "\n\nAs imagens foram obtidas no Wikimedia Commons; confira cada página e a licença antes de republicar. A narração é sintetizada localmente.\n",
        encoding="utf-8")
    print("Vídeo renderizado:", OUT/"infinity-lab-30s.mp4")
    print("Duração alvo: 30s | formato: 1080x1920 | cenas: 5")

if __name__ == "__main__":
    main()
