#!/usr/bin/env python3
"""
approval_ui.py - Dashboard web local de aprovação para o pipeline reel-style-clone.

Substitui o gate AskUserQuestion por uma interface visual (localhost). Mostra:
  - Ritmo:  resumo de saida/rhythm.json (ASL, classe de ritmo, nº de cortes, movimento)
            + cápsula de estilo de saida/style_guide.json
  - Stills: galeria de <root>/stills/*  → Aprovar / Rejeitar / Regerar + nota
  - Clipes: players de <root>/clipes_seedance/*  → Aprovar / Rejeitar + nota

Grava as decisões em <root>/approvals.json. O skill lê esse arquivo pra decidir o que segue.

Uso:
    python scripts/approval_ui.py --root ./meu_projeto [--port 8765]
    # depois abra http://localhost:8765

Sem dependências externas - só a stdlib do Python 3.
"""
import argparse
import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

# pastas reconhecidas (relativas ao --root)
STILLS_DIRS = ["stills"]
CLIPS_DIRS = ["clipes_seedance", "clips"]
INPUT_DIR = "input"          # vídeo de referência baixado/enviado
SAIDA_DIR = "saida"
APPROVALS = "approvals.json"
BRIEF = "brief.json"         # roteiro + estilo (modo sem referência)
SPEND = "spend.json"         # registro de custos por pedido

IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
VID_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}

ROOT = os.getcwd()
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # raiz do skill
_lock = threading.Lock()

# estado do job em andamento (download ou análise)
JOB = {"running": False, "kind": None, "log": "", "done": False, "error": None}
_job_lock = threading.Lock()


def _job_reset(kind):
    with _job_lock:
        JOB.update({"running": True, "kind": kind, "log": "", "done": False, "error": None})


def _job_log(line):
    with _job_lock:
        JOB["log"] += line.rstrip("\n") + "\n"


def _job_end(error=None):
    with _job_lock:
        JOB.update({"running": False, "done": True, "error": error})


def _run_stream(cmd, cwd=None):
    """Roda um comando transmitindo a saída pro log do job. Retorna o exit code."""
    _job_log("$ " + " ".join(cmd))
    try:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                             errors="replace", bufsize=1)
    except FileNotFoundError as e:
        _job_log(f"[erro] comando não encontrado: {e}")
        return 127
    for line in p.stdout:
        _job_log(line)
    p.wait()
    _job_log(f"[exit {p.returncode}]")
    return p.returncode


def _find_reference():
    """Retorna o caminho relativo do vídeo de referência em <root>/input, se houver."""
    d = os.path.join(ROOT, INPUT_DIR)
    if not os.path.isdir(d):
        return None
    vids = [n for n in sorted(os.listdir(d)) if os.path.splitext(n)[1].lower() in VID_EXT]
    return f"{INPUT_DIR}/{vids[0]}" if vids else None


def _do_fetch(url):
    """Baixa o vídeo de qualquer link via yt-dlp para <root>/input/."""
    _job_reset("fetch")
    out_dir = os.path.join(ROOT, INPUT_DIR)
    os.makedirs(out_dir, exist_ok=True)
    # limpa referência anterior
    for n in os.listdir(out_dir):
        try:
            os.remove(os.path.join(out_dir, n))
        except OSError:
            pass
    cmd = [sys.executable, "-m", "yt_dlp",
           "-f", "mp4/bestvideo+bestaudio/best",
           "--merge-output-format", "mp4",
           "--no-playlist", "--restrict-filenames",
           "-o", os.path.join(out_dir, "ref.%(ext)s"), url]
    rc = _run_stream(cmd)
    if rc != 0:
        _job_end(error=f"yt-dlp falhou (exit {rc}). Link privado/login? Tente outro link ou faça upload.")
    elif not _find_reference():
        _job_end(error="Download terminou mas nenhum vídeo foi encontrado.")
    else:
        _job_log(f"[ok] referência: {_find_reference()}")
        _job_end()


# ----------------------------- chaves / APIs (geração autônoma) -----------------------------
ASL_PRESET = {"frenetic": 0.8, "dynamic": 1.8, "measured": 3.5, "slow": 6.0}
IMG_SIZE = {"9:16": "portrait_16_9", "16:9": "landscape_16_9", "1:1": "square_hd"}

# --- Modelos de IMAGEM (stills). Família Flux compartilha o schema {prompt,image_size,num_images}. ---
IMAGE_OPTS = {
    "flux-schnell": {"label": "Flux schnell (rascunho, US$0,003)", "id": "fal-ai/flux/schnell", "fam": "flux"},
    "flux-dev":     {"label": "Flux dev (US$0,025)",    "id": "fal-ai/flux/dev",     "fam": "flux"},
    "flux-pro":     {"label": "Flux Pro 1.1 (US$0,04)",   "id": "fal-ai/flux-pro/v1.1", "fam": "flux"},
    "nano-banana":  {"label": "Nano Banana, Google (US$0,04)", "id": "fal-ai/nano-banana", "fam": "nano"},
    "seedream-v4":  {"label": "Seedream v4 (US$0,03)", "id": "fal-ai/bytedance/seedream/v4/text-to-image", "fam": "seedream"},
}

# --- Modelos de VÍDEO (opção = modelo + resolução, com rate USD/s real). ---
VIDEO_OPTS = {
    "wan-480p":      {"label": "Wan 2.2 480p (rascunho, US$0,04/s)", "fam": "wan", "res": "480p", "rate": 0.04},
    "wan-720p":      {"label": "Wan 2.2 720p (US$0,08/s)",            "fam": "wan", "res": "720p", "rate": 0.08},
    "hailuo-768p":   {"label": "Hailuo-02 768p (6s, US$0,045/s)", "fam": "hailuo", "res": "768P", "rate": 0.045},
    "seedance-480p": {"label": "Seedance 2.0 480p (US$0,45/s)",       "fam": "seedance", "res": "480p", "rate": 0.45},
    "seedance-720p": {"label": "Seedance 2.0 720p (FINAL, US$0,89/s)", "fam": "seedance", "res": "720p", "rate": 0.89},
}
VIDEO_ENDPOINTS = {
    "wan":      {"i2v": "fal-ai/wan/v2.2-a14b/image-to-video",          "t2v": "fal-ai/wan/v2.2-a14b/text-to-video"},
    "hailuo":   {"i2v": "fal-ai/minimax/hailuo-02/standard/image-to-video", "t2v": "fal-ai/minimax/hailuo-02/standard/text-to-video"},
    "seedance": {"i2v": "bytedance/seedance-2.0/fast/image-to-video",   "t2v": "bytedance/seedance-2.0/fast/text-to-video"},
}


def _video_opt(brief):
    return VIDEO_OPTS.get((brief or {}).get("video_model", "seedance-720p"), VIDEO_OPTS["seedance-720p"])


def _image_opt(brief):
    return IMAGE_OPTS.get((brief or {}).get("image_model", "flux-schnell"), IMAGE_OPTS["flux-schnell"])


def _raw_secs(sh):
    try:
        d = float(sh.get("duration") or 0)
    except (TypeError, ValueError):
        d = 0
    return d if d > 0 else 5.0


def _model_seconds(fam, sh):
    """Duração efetiva (s) que o modelo vai gerar, respeitando seus limites."""
    d = _raw_secs(sh)
    if fam == "seedance":
        return int(max(4, min(15, round(d))))       # Seedance: 4–15s
    if fam == "wan":
        return int(max(1, min(8, round(d))))         # Wan: ~1–8s
    if fam == "hailuo":
        return 6                                     # Hailuo standard: 6s fixos
    return int(max(3, min(12, round(d))))


def _video_payload(fam, res, secs, prompt, image_url=None, aspect="9:16"):
    p = {"prompt": prompt}
    if image_url:
        p["image_url"] = image_url
    if fam == "seedance":
        p.update({"resolution": res, "duration": secs, "aspect_ratio": aspect})
    elif fam == "wan":
        p.update({"resolution": res, "num_frames": int(secs * 16)})
    elif fam == "hailuo":
        p.update({"resolution": res, "duration": 6})
    return p


def _image_payload(fam, prompt, size):
    if fam == "flux":
        return {"prompt": prompt, "image_size": size, "num_images": 1}
    if fam == "seedream":
        return {"prompt": prompt, "image_size": size}
    if fam == "nano":
        return {"prompt": prompt, "num_images": 1}   # nano-banana usa prompt (sem image_size)
    return {"prompt": prompt}


def _estimate(scope="all"):
    """Estima custo de vídeo: durações por plano × rate do modelo de vídeo escolhido."""
    sl = _load_json(f"{SAIDA_DIR}/shotlist.json") or {}
    brief = _load_json(BRIEF) or {}
    opt = _video_opt(brief)
    fam, rate = opt["fam"], opt["rate"]
    shots = sl.get("shots", [])
    if scope == "approved":
        appr = _load_approvals()["stills"]
        shots = [s for s in shots if appr.get(s.get("still_file", ""), {}).get("status") == "approved"]
    clips, total_s = [], 0.0
    for s in shots:
        secs = _model_seconds(fam, s)
        total_s += secs
        clips.append({"id": s.get("id"), "label": s.get("label"),
                      "seconds": secs, "usd": round(secs * rate, 2)})
    return {"model": opt["label"], "resolution": opt["res"], "rate": rate, "n_clips": len(clips),
            "total_seconds": round(total_s, 1), "total_usd": round(total_s * rate, 2),
            "clips": clips, "has_shotlist": bool(sl.get("shots"))}


def _fal_key():
    k = os.environ.get("FAL_KEY")
    if k:
        return k.strip()
    # fallback: lê do config do Claude Code (~/.claude.json), em qualquer mcpServers.fal-ai.env
    try:
        with open(os.path.expanduser("~/.claude.json"), "r", encoding="utf-8") as f:
            data = json.load(f)

        def find(o):
            if isinstance(o, dict):
                srv = o.get("fal-ai")
                if isinstance(srv, dict):
                    env = srv.get("env") or {}
                    if env.get("FAL_KEY"):
                        return env["FAL_KEY"]
                for v in o.values():
                    r = find(v)
                    if r:
                        return r
            return None
        return (find(data) or "").strip() or None
    except Exception:
        return None


def _http_json(method, url, headers, data=None, timeout=180):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _fal_run(model, payload):
    """Submete um job na fila do fal, faz poll até COMPLETED e retorna o resultado."""
    key = _fal_key()
    if not key:
        raise RuntimeError("FAL_KEY não encontrada (env nem ~/.claude.json).")
    h = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    sub = _http_json("POST", f"https://queue.fal.run/{model}", h, payload)
    ru = sub.get("response_url")
    if not ru:
        raise RuntimeError(f"fal não enfileirou: {sub}")
    short = model.split("/")[-1]
    while True:
        time.sleep(3)
        st = _http_json("GET", ru + "/status", h)
        s = st.get("status", "")
        if s in ("COMPLETED",):
            break
        if s in ("FAILED", "ERROR"):
            raise RuntimeError(f"fal job falhou ({short}): {st}")
    res = _http_json("GET", ru, h)
    if "detail" in res and not ("video" in res or "images" in res):
        raise RuntimeError(f"fal erro ({short}): {res['detail']}")
    return res


def _download(url, dest):
    urllib.request.urlretrieve(url, dest)


def _gemini_shotlist(brief):
    """Usa o Gemini pra transformar o roteiro em shot list com prompts Seedance."""
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
    instr = (
        "Você é diretor de fotografia + editor. Transforme o ROTEIRO numa lista de planos para o Seedance 2.0.\n"
        "Para CADA plano escreva no formato Director Formula (Subject + Action + Scene + Camera + Lighting/Style + Audio + Constraints).\n"
        "REGRAS anti-slop: nada de 'cinematic/epic/8K/masterpiece'; use detalhe observável (escala de plano, movimento de câmera com endpoint, fonte de luz, material).\n"
        "still_prompt = descrição visual completa do frame (para gerar a imagem).\n"
        "motion_prompt = SÓ o que a imagem não mostra: movimento, câmera (1 move com endpoint), timing, áudio, preservação (para animar via I2V).\n"
        "Responda APENAS JSON: {\"shots\":[{\"id\":1,\"label\":\"curto-sem-espaco\",\"duration\":<seg>,\"still_prompt\":\"...\",\"motion_prompt\":\"...\"}]}"
    )
    prompt = (
        f"{instr}\n\nROTEIRO:\n{brief.get('roteiro','')}\n\n"
        f"DIREÇÃO DE ESTILO: {brief.get('style') or '(livre, escolha algo coerente)'}\n"
        f"RITMO ALVO: {brief.get('rhythm','auto')}\nASPECT: {brief.get('aspect','9:16')}\n"
    )
    resp = client.models.generate_content(
        model="gemini-3.5-flash", contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    return json.loads(resp.text)


def _write_guides(brief, shots):
    saida = os.path.join(ROOT, SAIDA_DIR)
    os.makedirs(saida, exist_ok=True)
    durs = [float(s.get("duration") or 0) for s in shots] or [0]
    rc = brief.get("rhythm", "auto")
    asl = ASL_PRESET.get(rc) or (sum(durs) / len(durs) if durs else None)
    with open(os.path.join(saida, "rhythm.json"), "w", encoding="utf-8") as f:
        json.dump({"asl": round(asl, 2) if asl else None,
                   "rhythm_class": rc if rc != "auto" else "derivado-do-roteiro",
                   "n_cuts": len(shots), "duration": round(sum(durs), 1),
                   "detector": "script-only", "scenes": durs}, f, ensure_ascii=False, indent=2)
    style = brief.get("style") or ""
    with open(os.path.join(saida, "style_guide.json"), "w", encoding="utf-8") as f:
        json.dump({"look": style, "mood": style,
                   "movement": {"dominant_camera_movement": "definido por plano"},
                   "seedance_style_capsule": style}, f, ensure_ascii=False, indent=2)


def _do_plan():
    """Só Gemini: monta shot list + guias sintéticas. NÃO gera nada no fal (de graça/barato)."""
    _job_reset("plan")
    brief = _load_json(BRIEF)
    if not brief:
        _job_end(error="Sem brief.json - salve o roteiro primeiro.")
        return
    try:
        _job_log("[gemini] montando shot list a partir do roteiro...")
        sl = _gemini_shotlist(brief)
        shots = sl.get("shots", [])
        if not shots:
            _job_end(error="Gemini não retornou planos.")
            return
        _write_guides(brief, shots)
        with open(os.path.join(ROOT, SAIDA_DIR, "shotlist.json"), "w", encoding="utf-8") as f:
            json.dump(sl, f, ensure_ascii=False, indent=2)
        _job_log(f"[gemini] {len(shots)} planos prontos. Revise o custo estimado antes de gerar vídeo.")
        _job_end()
    except Exception as e:
        _job_end(error=f"{type(e).__name__}: {e}")


def _do_generate():
    """Stills (I2V, barato via Flux) ou vídeos (T2V, CARO). Reaproveita shotlist.json se existir."""
    _job_reset("generate")
    brief = _load_json(BRIEF)
    if not brief:
        _job_end(error="Sem brief.json - salve o roteiro primeiro.")
        return
    try:
        sl = _load_json(f"{SAIDA_DIR}/shotlist.json")
        if not (sl and sl.get("shots")):
            _job_log("[gemini] montando shot list...")
            sl = _gemini_shotlist(brief)
            _write_guides(brief, sl.get("shots", []))
        shots = sl.get("shots", [])
        if not shots:
            _job_end(error="Sem planos.")
            return
        aspect = brief.get("aspect", "9:16")
        genmode = brief.get("genmode", "i2v")
        _job_log(f"[gerar] {len(shots)} planos. modo={genmode}, aspect={aspect}")

        if genmode == "t2v":
            cdir = os.path.join(ROOT, "clipes_seedance")
            os.makedirs(cdir, exist_ok=True)
            opt = _video_opt(brief)
            fam, resol = opt["fam"], opt["res"]
            ep = VIDEO_ENDPOINTS[fam]["t2v"]
            for i, sh in enumerate(shots, 1):
                lbl = (sh.get("label") or f"shot{i}")[:24]
                secs = _model_seconds(fam, sh)
                _job_log(f"[{fam} t2v] {i}/{len(shots)} - {lbl} ({secs}s @ {resol})")
                payload = _video_payload(fam, resol, secs,
                                         sh.get("motion_prompt") or sh.get("still_prompt"), aspect=aspect)
                res = _fal_run(ep, payload)
                _download(res["video"]["url"], os.path.join(cdir, f"{i:03d}_{lbl}.mp4"))
                _job_log(f"  ✓ clipe {i:03d}")
        else:
            sdir = os.path.join(ROOT, "stills")
            os.makedirs(sdir, exist_ok=True)
            size = IMG_SIZE.get(aspect, "portrait_16_9")
            iopt = _image_opt(brief)
            _job_log(f"[imagem] modelo: {iopt['label']}")
            for i, sh in enumerate(shots, 1):
                lbl = (sh.get("label") or f"shot{i}")[:24]
                _job_log(f"[{iopt['id'].split('/')[-1]}] still {i}/{len(shots)} - {lbl}")
                res = _fal_run(iopt["id"], _image_payload(iopt["fam"], sh.get("still_prompt"), size))
                url = res["images"][0]["url"]
                sh["still_url"] = url
                sh["still_file"] = f"stills/{i:03d}_{lbl}.png"
                _download(url, os.path.join(sdir, f"{i:03d}_{lbl}.png"))
                _job_log(f"  ✓ still {i:03d}")
        # salva shotlist (com still_url p/ a etapa de animação)
        with open(os.path.join(ROOT, SAIDA_DIR, "shotlist.json"), "w", encoding="utf-8") as f:
            json.dump(sl, f, ensure_ascii=False, indent=2)
        _job_end()
    except Exception as e:
        _job_end(error=f"{type(e).__name__}: {e}")


def _do_animate():
    """I2V: anima os stills APROVADOS (na aba Stills) em clipes via Seedance."""
    _job_reset("animate")
    sl = _load_json(f"{SAIDA_DIR}/shotlist.json")
    if not sl:
        _job_end(error="Sem shotlist.json - gere os stills primeiro.")
        return
    appr = _load_approvals()["stills"]
    shots = [s for s in sl.get("shots", [])
             if appr.get(s.get("still_file", ""), {}).get("status") == "approved"]
    if not shots:
        _job_end(error="Nenhum still aprovado. Aprove na aba Stills primeiro.")
        return
    brief = _load_json(BRIEF) or {}
    opt = _video_opt(brief)
    fam, resol = opt["fam"], opt["res"]
    ep = VIDEO_ENDPOINTS[fam]["i2v"]
    try:
        cdir = os.path.join(ROOT, "clipes_seedance")
        os.makedirs(cdir, exist_ok=True)
        _job_log(f"[{fam} i2v] animando {len(shots)} still(s) aprovado(s) @ {resol} - {opt['label']}")
        for sh in shots:
            i = sh.get("id", 0)
            lbl = (sh.get("label") or f"shot{i}")[:24]
            if not sh.get("still_url"):
                _job_log(f"  ! shot {i} sem still_url - pulando")
                continue
            secs = _model_seconds(fam, sh)
            _job_log(f"[{fam} i2v] shot {i} - {lbl} ({secs}s @ {resol})")
            payload = _video_payload(fam, resol, secs,
                                     sh.get("motion_prompt") or "subtle natural motion, one slow camera move",
                                     image_url=sh["still_url"], aspect=brief.get("aspect", "9:16"))
            res = _fal_run(ep, payload)
            _download(res["video"]["url"], os.path.join(cdir, f"{int(i):03d}_{lbl}.mp4"))
            _job_log(f"  ✓ clipe {int(i):03d}")
        _job_end()
    except Exception as e:
        _job_end(error=f"{type(e).__name__}: {e}")


def _do_analyze():
    """Roda analyze_rhythm.py + extract_style.py sobre a referência."""
    _job_reset("analyze")
    ref = _find_reference()
    if not ref:
        _job_end(error="Nenhum vídeo de referência. Baixe ou faça upload primeiro.")
        return
    ref_abs = os.path.join(ROOT, ref)
    saida = os.path.join(ROOT, SAIDA_DIR)
    scripts = os.path.join(SKILL_DIR, "scripts")
    rc1 = _run_stream([sys.executable, os.path.join(scripts, "analyze_rhythm.py"),
                       "--input", ref_abs, "--out", saida])
    _job_log("--- camada B (Gemini) ---")
    rc2 = _run_stream([sys.executable, os.path.join(scripts, "extract_style.py"),
                       "--input", ref_abs, "--out", saida])
    if rc1 != 0:
        _job_end(error="analyze_rhythm falhou - veja o log.")
    elif rc2 != 0:
        _job_end(error="extract_style (Gemini) falhou - confira GEMINI_API_KEY/cota.")
    else:
        _job_end()


# ----------------------------- estado / arquivos -----------------------------
def _scan(dirs, exts):
    out = []
    for d in dirs:
        full = os.path.join(ROOT, d)
        if not os.path.isdir(full):
            continue
        for name in sorted(os.listdir(full)):
            if os.path.splitext(name)[1].lower() in exts:
                rel = f"{d}/{name}"
                out.append({"key": rel, "name": name, "dir": d})
    return out


def _load_json(rel):
    p = os.path.join(ROOT, rel)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _load_approvals():
    data = _load_json(APPROVALS) or {}
    data.setdefault("stills", {})
    data.setdefault("clips", {})
    return data


def _save_approvals(data):
    with _lock:
        with open(os.path.join(ROOT, APPROVALS), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


def _rhythm_summary():
    r = _load_json(f"{SAIDA_DIR}/rhythm.json")
    if not r:
        return None
    scenes = r.get("scenes") or r.get("cuts") or []
    summary = {
        "asl": r.get("asl") or r.get("average_shot_length"),
        "rhythm_class": r.get("rhythm_class") or r.get("class"),
        "n_cuts": r.get("n_cuts") or (len(scenes) if scenes else None),
        "duration": r.get("duration") or r.get("total_duration"),
        "detector": r.get("detector"),
    }
    sg = _load_json(f"{SAIDA_DIR}/style_guide.json")
    if sg:
        mv = sg.get("movement") or {}
        summary["dominant_camera_movement"] = mv.get("dominant_camera_movement") or mv.get("dominant")
        summary["look"] = sg.get("look")
        summary["mood"] = sg.get("mood")
        summary["seedance_style_capsule"] = sg.get("seedance_style_capsule") or sg.get("style_capsule")
    return summary


def _stills_mothers(appr, brief):
    """Stills como imagem-mãe (1 por plano) com histórico de versões (versions.json)."""
    sl = _load_json(f"{SAIDA_DIR}/shotlist.json") or {}
    ver = _load_json("versions.json") or {}
    opt = _video_opt(brief)
    out = []
    for shot in sl.get("shots", []):
        key = shot.get("label")
        slot = ver.get(key)
        if not slot or not slot.get("versions"):
            continue
        versions = slot["versions"]
        sel = slot.get("selected", versions[-1]["v"])
        selv = next((x for x in versions if x["v"] == sel), versions[-1])
        a = appr["stills"].get(key, {"status": "pending", "note": ""})
        secs = _model_seconds(opt["fam"], shot)
        out.append({
            "key": key, "name": key, "id": shot.get("id"),
            "media": selv["file"], "selected": sel, "n_versions": len(versions),
            "versions": [{"v": x["v"], "media": x["file"], "model": x.get("model", ""),
                          "prompt": x.get("prompt", "")} for x in versions],
            "image_model": selv.get("model", ""), "image_prompt": selv.get("prompt", ""),
            "status": a.get("status", "pending"), "note": a.get("note", ""),
            "clip_seconds": secs, "clip_usd": round(secs * opt["rate"], 2),
            "video_model": opt["label"], "motion_prompt": shot.get("motion_prompt", ""),
            "onscreen": shot.get("onscreen", ""),
        })
    return out


def _state():
    appr = _load_approvals()
    brief = _load_json(BRIEF) or {}
    clips = _scan(CLIPS_DIRS, VID_EXT)
    # stills: modo imagem-mãe (versionado) se houver versions.json; senão scan simples
    if _load_json("versions.json"):
        stills = _stills_mothers(appr, brief)
    else:
        stills = _scan(STILLS_DIRS, IMG_EXT)
        for s in stills:
            s.update(appr["stills"].get(s["key"], {"status": "pending", "note": ""}))
            s["media"] = s["key"]
    for c in clips:
        c.update(appr["clips"].get(c["key"], {"status": "pending", "note": ""}))
        c["media"] = c["key"]

    def counts(items):
        c = {"approved": 0, "rejected": 0, "regenerate": 0, "pending": 0}
        for it in items:
            c[it.get("status", "pending")] = c.get(it.get("status", "pending"), 0) + 1
        return c

    spend = _load_json(SPEND) or {"total_usd": 0, "entries": []}
    return {
        "root": ROOT,
        "reference": _find_reference(),
        "brief": _load_json(BRIEF),
        "spend": spend,
        "rhythm": _rhythm_summary(),
        "stills": stills,
        "clips": clips,
        "stills_counts": counts(stills),
        "clips_counts": counts(clips),
    }


# ----------------------------- HTTP handler -----------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass  # silencioso

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            return self._send(200, HTML, "text/html; charset=utf-8")
        if u.path == "/api/state":
            return self._send(200, _state())
        if u.path == "/api/job":
            with _job_lock:
                return self._send(200, dict(JOB))
        if u.path == "/api/estimate":
            scope = parse_qs(u.query).get("scope", ["all"])[0]
            return self._send(200, _estimate(scope))
        if u.path == "/media":
            rel = unquote(parse_qs(u.query).get("f", [""])[0])
            return self._serve_media(rel)
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/fetch":
            n = int(self.headers.get("Content-Length", 0))
            try:
                url = (json.loads(self.rfile.read(n) or b"{}")).get("url", "").strip()
            except Exception:
                return self._send(400, {"error": "bad json"})
            if not url:
                return self._send(400, {"error": "url vazia"})
            with _job_lock:
                if JOB["running"]:
                    return self._send(409, {"error": "já há um job rodando"})
            threading.Thread(target=_do_fetch, args=(url,), daemon=True).start()
            return self._send(200, {"ok": True, "started": "fetch"})
        if u.path == "/api/analyze":
            with _job_lock:
                if JOB["running"]:
                    return self._send(409, {"error": "já há um job rodando"})
            threading.Thread(target=_do_analyze, daemon=True).start()
            return self._send(200, {"ok": True, "started": "analyze"})
        if u.path == "/api/plan":
            with _job_lock:
                if JOB["running"]:
                    return self._send(409, {"error": "já há um job rodando"})
            threading.Thread(target=_do_plan, daemon=True).start()
            return self._send(200, {"ok": True, "started": "plan"})
        if u.path == "/api/generate":
            n = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                body = {}
            brief = _load_json(BRIEF) or {}
            # TRAVA DE CUSTO: gerar vídeo (T2V) exige confirmação explícita.
            if brief.get("genmode") == "t2v" and not body.get("confirm"):
                return self._send(402, {"error": "VÍDEO custa caro - confirme antes (T2V gera vídeo direto).",
                                        "needs_confirm": True})
            with _job_lock:
                if JOB["running"]:
                    return self._send(409, {"error": "já há um job rodando"})
            threading.Thread(target=_do_generate, daemon=True).start()
            return self._send(200, {"ok": True, "started": "generate"})
        if u.path == "/api/animate":
            n = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                body = {}
            # TRAVA DE CUSTO: animar = gerar vídeo no Seedance. Só com confirmação explícita.
            if not body.get("confirm"):
                return self._send(402, {"error": "VÍDEO custa caro - confirme antes de animar.",
                                        "needs_confirm": True})
            with _job_lock:
                if JOB["running"]:
                    return self._send(409, {"error": "já há um job rodando"})
            threading.Thread(target=_do_animate, daemon=True).start()
            return self._send(200, {"ok": True, "started": "animate"})
        if u.path == "/api/upload":
            fname = self.headers.get("X-Filename", "ref.mp4")
            ext = os.path.splitext(fname)[1].lower() or ".mp4"
            if ext not in VID_EXT:
                return self._send(400, {"error": f"extensão não suportada: {ext}"})
            n = int(self.headers.get("Content-Length", 0))
            out_dir = os.path.join(ROOT, INPUT_DIR)
            os.makedirs(out_dir, exist_ok=True)
            for nm in os.listdir(out_dir):
                try:
                    os.remove(os.path.join(out_dir, nm))
                except OSError:
                    pass
            dest = os.path.join(out_dir, "ref" + ext)
            remaining = n
            with open(dest, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            return self._send(200, {"ok": True, "reference": f"{INPUT_DIR}/ref{ext}"})
        if u.path == "/api/brief":
            n = int(self.headers.get("Content-Length", 0))
            try:
                payload = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._send(400, {"error": "bad json"})
            if not (payload.get("roteiro") or "").strip():
                return self._send(400, {"error": "roteiro vazio"})
            payload["mode"] = "script-only"
            with _lock:
                with open(os.path.join(ROOT, BRIEF), "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False, indent=2)
            return self._send(200, {"ok": True})
        if u.path == "/api/select-version":
            n = int(self.headers.get("Content-Length", 0))
            try:
                p = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._send(400, {"error": "bad json"})
            key, v = p.get("key"), p.get("v")
            with _lock:
                ver = _load_json("versions.json") or {}
                slot = ver.get(key)
                if not slot:
                    return self._send(404, {"error": "plano não encontrado"})
                slot["selected"] = v
                with open(os.path.join(ROOT, "versions.json"), "w", encoding="utf-8") as f:
                    json.dump(ver, f, ensure_ascii=False, indent=2)
                # aponta o shotlist pra versão selecionada (usada na animação)
                selv = next((x for x in slot["versions"] if x["v"] == v), None)
                slp = os.path.join(ROOT, SAIDA_DIR, "shotlist.json")
                sl = _load_json(f"{SAIDA_DIR}/shotlist.json")
                if sl and selv:
                    for sh in sl.get("shots", []):
                        if sh.get("label") == key:
                            sh["still_file"] = selv["file"]
                            sh["still_url"] = selv.get("url", "")
                    with open(slp, "w", encoding="utf-8") as f:
                        json.dump(sl, f, ensure_ascii=False, indent=2)
            return self._send(200, {"ok": True})
        if u.path == "/api/decision":
            n = int(self.headers.get("Content-Length", 0))
            try:
                payload = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._send(400, {"error": "bad json"})
            kind = payload.get("kind")      # 'stills' | 'clips'
            key = payload.get("key")
            status = payload.get("status")  # approved|rejected|regenerate|pending
            note = payload.get("note", "")
            if kind not in ("stills", "clips") or not key:
                return self._send(400, {"error": "kind/key inválidos"})
            appr = _load_approvals()
            appr[kind][key] = {"status": status, "note": note}
            _save_approvals(appr)
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "not found"})

    def _serve_media(self, rel):
        # impede path traversal
        rel = rel.replace("\\", "/").lstrip("/")
        full = os.path.normpath(os.path.join(ROOT, rel))
        if not full.startswith(os.path.normpath(ROOT)) or not os.path.isfile(full):
            return self._send(404, {"error": "arquivo não encontrado"})
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        size = os.path.getsize(full)
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            try:
                s, _, e = rng[6:].partition("-")
                start = int(s) if s else 0
                end = int(e) if e else size - 1
                end = min(end, size - 1)
                length = end - start + 1
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                with open(full, "rb") as f:
                    f.seek(start)
                    self.wfile.write(f.read(length))
                return
            except Exception:
                pass
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


# ----------------------------- frontend (página única) -----------------------------
HTML = r"""<!doctype html>
<html lang="pt-br"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>reel-style-clone · Aprovação</title>
<style>
  :root{
    --bg:#0a0b0d; --surface:#111317; --surface-2:#161a1f; --raise:#1b2027;
    --line:#23272f; --line-soft:#1b1f26;
    --txt:#eceef1; --mut:#9aa2ad; --faint:#6a727d;
    --acc:#4e7dff; --acc-press:#3f6bf0; --acc-weak:rgba(78,125,255,.14);
    --ok:#41c489; --no:#e2584e; --re:#e0a23c;
    --r:13px; --r-sm:9px; --pill:999px;
    --sh-1:0 1px 2px rgba(0,0,0,.45); --sh-2:0 10px 34px rgba(0,0,0,.42);
    --mono:ui-monospace,"SF Mono","Cascadia Code","JetBrains Mono",Consolas,monospace;
    --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,"Helvetica Neue",Arial,sans-serif;
    --ease:cubic-bezier(.16,1,.3,1);
  }
  *{box-sizing:border-box}
  html{-webkit-text-size-adjust:100%}
  body{margin:0;background:
      radial-gradient(1200px 600px at 78% -8%,rgba(78,125,255,.06),transparent 60%),var(--bg);
    color:var(--txt);font:14px/1.55 var(--sans);
    -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility;letter-spacing:.1px}
  ::selection{background:var(--acc-weak)}
  :focus-visible{outline:2px solid var(--acc);outline-offset:2px;border-radius:6px}

  header{position:sticky;top:0;z-index:20;display:flex;gap:18px;align-items:center;
    padding:13px 22px;background:color-mix(in srgb,var(--bg) 78%,transparent);
    backdrop-filter:saturate(150%) blur(14px);border-bottom:1px solid var(--line-soft)}
  .brand{display:flex;align-items:center;gap:10px}
  .brand .mark{width:26px;height:26px;border-radius:8px;display:grid;place-items:center;
    background:linear-gradient(150deg,var(--acc),#7a4dff);box-shadow:0 4px 14px rgba(78,125,255,.4)}
  .brand .mark svg{width:13px;height:13px;fill:#fff}
  .brand h1{font-size:14.5px;margin:0;font-weight:650;letter-spacing:-.2px}
  .brand small{display:block;font:11px/1 var(--mono);color:var(--faint);margin-top:3px;letter-spacing:0}
  .cost-chip{margin-left:auto;font:12px/1 var(--mono);color:var(--mut);background:var(--surface);
    border:1px solid var(--line);border-radius:var(--pill);padding:7px 13px;white-space:nowrap}
  .cost-chip b{color:var(--ok);font-weight:600}
  .tabs{display:flex;gap:3px;margin-left:14px;background:var(--surface);
    border:1px solid var(--line-soft);border-radius:11px;padding:4px}
  .tabs button{background:transparent;border:0;color:var(--mut);padding:7px 14px;border-radius:8px;
    cursor:pointer;font-size:13px;font-weight:520;transition:color .15s,background .15s}
  .tabs button:hover{color:var(--txt)}
  .tabs button.on{background:var(--raise);color:var(--txt);box-shadow:var(--sh-1)}
  .tabs button span{font:10.5px/1 var(--mono);color:var(--faint);margin-left:5px}
  .tabs button.on span{color:var(--acc)}

  main{padding:30px 22px 80px;max-width:1240px;margin:0 auto;animation:fade .4s var(--ease)}
  @keyframes fade{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}

  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(248px,1fr));gap:18px}
  .card{background:var(--surface);border:1px solid var(--line-soft);border-radius:var(--r);
    overflow:hidden;display:flex;flex-direction:column;box-shadow:var(--sh-1);
    transition:transform .2s var(--ease),border-color .2s,box-shadow .2s}
  .card:hover{transform:translateY(-3px);box-shadow:var(--sh-2);border-color:var(--line)}
  .card.approved{border-color:color-mix(in srgb,var(--ok) 55%,var(--line))}
  .card.rejected{border-color:color-mix(in srgb,var(--no) 55%,var(--line));opacity:.62}
  .card.regenerate{border-color:color-mix(in srgb,var(--re) 55%,var(--line))}
  .card .media{position:relative;background:#000 linear-gradient(135deg,#16181d,#0c0d10);
    aspect-ratio:1/1;display:flex;align-items:center;justify-content:center;overflow:hidden}
  .card.clip .media{aspect-ratio:9/16;max-height:380px}
  .card img,.card video{width:100%;height:100%;object-fit:cover;display:block}
  .card .body{padding:12px 13px;display:flex;flex-direction:column;gap:9px}
  .card .name{font:11.5px/1.3 var(--mono);color:var(--mut);word-break:break-all}
  .clipmeta{display:flex;justify-content:space-between;align-items:center;font:11.5px/1 var(--mono);color:var(--faint)}
  .clipmeta .cost{color:var(--re);font-weight:600}
  .grid.stills-grid{grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:20px}
  .grid.land{grid-template-columns:repeat(auto-fill,minmax(440px,1fr))}
  .card.still .media{max-height:600px}
  .card.clip .media,.card.still .media{aspect-ratio:auto}
  .card.still img{cursor:zoom-in}
  .vbadge{font:10px/1 var(--mono);color:var(--acc);background:var(--acc-weak);padding:3px 7px;border-radius:5px;margin-left:6px}
  .vstrip{display:flex;gap:6px;flex-wrap:wrap}
  .vstrip img{width:42px;height:58px;object-fit:cover;border-radius:6px;cursor:pointer;
    border:2px solid transparent;opacity:.55;transition:opacity .15s,border-color .15s}
  .vstrip img:hover{opacity:1}
  .vstrip img.sel{border-color:var(--acc);opacity:1}
  .lb{position:fixed;inset:0;z-index:100;background:rgba(6,7,9,.93);display:none;
    align-items:center;justify-content:center;cursor:zoom-out;padding:24px;backdrop-filter:blur(4px)}
  .lb.on{display:flex;animation:fade .2s var(--ease)}
  .lb img{max-width:96vw;max-height:94vh;object-fit:contain;border-radius:10px;box-shadow:0 24px 90px rgba(0,0,0,.7)}
  .vprompt{font-size:11.5px;border-top:1px solid var(--line-soft);padding-top:8px}
  .vprompt summary{color:var(--mut);cursor:pointer;font:11px/1 var(--mono);letter-spacing:.3px;list-style:none}
  .vprompt summary::-webkit-details-marker{display:none}
  .vprompt summary:before{content:"› ";color:var(--acc)}
  .vprompt[open] summary:before{content:"⌄ "}
  .vprompt div{color:var(--mut);line-height:1.5;margin-top:7px;max-height:130px;overflow:auto}
  .row{display:flex;gap:6px}
  .row button{flex:1;border:1px solid var(--line);background:var(--surface-2);color:var(--mut);
    padding:8px 0;border-radius:var(--r-sm);cursor:pointer;font-size:12px;font-weight:550;
    transition:transform .12s,background .15s,color .15s,border-color .15s}
  .row button:hover{color:var(--txt);border-color:var(--mut)}
  .row button:active{transform:scale(.96)}
  .row button.ok.sel{background:var(--ok);border-color:var(--ok);color:#062414;font-weight:650}
  .row button.no.sel{background:var(--no);border-color:var(--no);color:#2c0705;font-weight:650}
  .row button.re.sel{background:var(--re);border-color:var(--re);color:#281a04;font-weight:650}

  textarea,select,.urlrow input{width:100%;background:var(--surface-2);border:1px solid var(--line);
    color:var(--txt);border-radius:var(--r-sm);padding:10px 12px;font:13px var(--sans);transition:border-color .15s,box-shadow .15s}
  textarea{resize:vertical;min-height:36px;line-height:1.5}
  textarea:focus,select:focus,.urlrow input:focus{border-color:var(--acc);box-shadow:0 0 0 3px var(--acc-weak);outline:none}
  textarea::placeholder,.urlrow input::placeholder{color:var(--faint)}
  textarea.big{min-height:230px;font:13px/1.6 var(--mono)}
  select{flex:1;cursor:pointer;appearance:none;
    background-image:linear-gradient(45deg,transparent 50%,var(--mut) 50%),linear-gradient(135deg,var(--mut) 50%,transparent 50%);
    background-position:calc(100% - 16px) center,calc(100% - 11px) center;background-size:5px 5px,5px 5px;background-repeat:no-repeat;padding-right:32px}

  .rhythm{display:grid;grid-template-columns:1fr 1fr;gap:18px}
  .rhythm .panel{margin:0}
  .kv{display:grid;grid-template-columns:max-content 1fr;gap:11px 18px;margin-top:4px}
  .kv .k{color:var(--faint);font-size:12.5px}
  .kv .v{color:var(--txt);font-variant-numeric:tabular-nums}
  .kv .v.num{font:13px/1.4 var(--mono);color:var(--acc)}
  .pill{display:inline-flex;align-items:center;gap:6px;padding:4px 11px;border-radius:var(--pill);
    font:11px/1 var(--mono);color:var(--mut);background:var(--surface-2);border:1px solid var(--line)}

  .empty{color:var(--faint);padding:56px 28px;text-align:center;border:1px dashed var(--line);
    border-radius:var(--r);background:var(--surface);line-height:1.7}
  .empty code{font:12px var(--mono);color:var(--mut);background:var(--surface-2);padding:1px 6px;border-radius:5px}

  .ref{display:flex;flex-direction:column;gap:18px;max-width:780px}
  .panel{background:var(--surface);border:1px solid var(--line-soft);border-radius:var(--r);
    padding:20px;box-shadow:var(--sh-1)}
  .panel h3{margin:0 0 14px;font-size:13.5px;font-weight:620;letter-spacing:-.1px}
  .drop{border:1.5px dashed var(--line);border-radius:var(--r);padding:38px;text-align:center;
    color:var(--mut);cursor:pointer;transition:border-color .18s,background .18s,color .18s}
  .drop:hover{border-color:var(--mut);color:var(--txt)}
  .drop.over{border-color:var(--acc);color:var(--txt);background:var(--acc-weak)}
  .urlrow{display:flex;gap:9px;flex-wrap:wrap}
  .urlrow input{flex:1;min-width:180px}

  .btn{background:var(--acc);border:1px solid var(--acc);color:#fff;padding:10px 18px;border-radius:var(--r-sm);
    cursor:pointer;font-size:13px;font-weight:600;letter-spacing:.1px;
    transition:transform .12s,background .15s,box-shadow .15s;box-shadow:0 2px 10px rgba(78,125,255,.28)}
  .btn:hover{background:var(--acc-press);transform:translateY(-1px);box-shadow:0 5px 16px rgba(78,125,255,.36)}
  .btn:active{transform:scale(.98)}
  .btn:disabled{opacity:.5;cursor:default;transform:none;box-shadow:none}
  .btn.ghost{background:transparent;color:var(--txt);border-color:var(--line);box-shadow:none}
  .btn.ghost:hover{background:var(--surface-2);border-color:var(--mut)}

  .log{background:#07080a;border:1px solid var(--line-soft);border-radius:var(--r-sm);padding:13px 14px;
    font:12px/1.6 var(--mono);white-space:pre-wrap;max-height:300px;overflow:auto;color:#aeb6c2;
    box-shadow:inset 0 1px 0 rgba(255,255,255,.02)}
  .ref video{width:100%;border-radius:var(--r-sm);background:#000;max-height:360px;border:1px solid var(--line-soft)}
  .hint{color:var(--faint);font-size:12px;margin-top:9px;line-height:1.6}
  .hint b{color:var(--mut);font-weight:600}
  .ok-txt{color:var(--ok)} .err-txt{color:var(--no)}
  .sum{display:flex;gap:16px;font:12px var(--mono);color:var(--faint);align-items:center;margin-bottom:4px}
  .sum b{color:var(--txt)} .sum .a{color:var(--ok)} .sum .r{color:var(--no)} .sum .g{color:var(--re)}

  @media (max-width:680px){
    .rhythm{grid-template-columns:1fr} .tabs{flex-wrap:wrap} header{flex-wrap:wrap}
    .grid{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px}
  }
  @media (prefers-reduced-motion:reduce){
    *,main,.card,.btn,.row button{animation:none!important;transition:none!important}
  }
</style></head>
<body>
<header>
  <div class="brand">
    <span class="mark"><svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg></span>
    <div><h1>Reel Studio</h1><small id="root">reel-style-clone</small></div>
  </div>
  <span class="cost-chip" id="costchip" title="gasto total no fal neste projeto">US$ 0,00</span>
  <div class="tabs">
    <button data-t="ref" class="on">Referência</button>
    <button data-t="script">Roteiro</button>
    <button data-t="rhythm">Ritmo</button>
    <button data-t="stills">Stills <span id="cs"></span></button>
    <button data-t="clips">Clipes <span id="cc"></span></button>
    <button data-t="cost">Custos</button>
  </div>
</header>
<main>
  <div id="view"></div>
</main>
<div class="lb" id="lb" onclick="this.classList.remove('on')"><img id="lbimg" alt=""></div>
<script>
let TAB="ref", STATE=null, JOBTIMER=null;
const $=s=>document.querySelector(s);
const esc=s=>(s==null?"":String(s)).replace(/[&<>]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
const IMG_MODELS=[["flux-schnell","Imagem: Flux schnell (rascunho, US$0,003)"],["flux-dev","Imagem: Flux dev (US$0,025)"],["flux-pro","Imagem: Flux Pro 1.1 (US$0,04)"],["nano-banana","Imagem: Nano Banana, Google (US$0,04)"],["seedream-v4","Imagem: Seedream v4 (US$0,03)"]];
const VID_MODELS=[["wan-480p","Vídeo: Wan 2.2 480p (rascunho, US$0,04/s)"],["wan-720p","Vídeo: Wan 2.2 720p (US$0,08/s)"],["hailuo-768p","Vídeo: Hailuo-02 768p (6s, US$0,045/s)"],["seedance-480p","Vídeo: Seedance 2.0 480p (US$0,45/s)"],["seedance-720p","Vídeo: Seedance 2.0 720p (FINAL, US$0,89/s)"]];

async function load(soft){
  STATE=await (await fetch("/api/state")).json();
  $("#root").textContent=STATE.root;
  const sc=STATE.stills_counts, cc=STATE.clips_counts;
  $("#cs").textContent=`(${sc.approved}/${STATE.stills.length})`;
  $("#cc").textContent=`(${cc.approved}/${STATE.clips.length})`;
  const sp=STATE.spend||{total_usd:0};
  $("#costchip").innerHTML=`gasto: <b>US$ ${Number(sp.total_usd||0).toFixed(2)}</b>`;
  // refresh automático: não re-renderiza enquanto o usuário interage (senão fecha prompt / perde nota)
  if(soft){
    if(TAB==="ref"||TAB==="script") return;
    const ae=document.activeElement;
    const typing=ae && (ae.tagName==="TEXTAREA"||ae.tagName==="INPUT"||ae.tagName==="SUMMARY");
    const promptOpen=$("#view").querySelector("details[open]");
    const lbOpen=$("#lb") && $("#lb").classList.contains("on");
    if(typing||promptOpen||lbOpen) return;
  }
  render();
}
function sumLine(items,counts){
  return `<div class="sum"><span>total <b>${items.length}</b></span>
    <span class="a">✓ ${counts.approved}</span>
    <span class="r">✗ ${counts.rejected}</span>
    <span class="g">↻ ${counts.regenerate}</span>
    <span>· pend. ${counts.pending}</span></div>`;
}
function render(){
  const v=$("#view");
  if(TAB==="ref"){
    const ref=STATE.reference;
    const player=ref?`<div class="panel"><h3>Referência atual</h3>
        <video src="/media?f=${encodeURIComponent(ref)}" controls preload="metadata"></video>
        <div class="hint">${esc(ref)}</div>
        <div style="margin-top:12px"><button class="btn" id="bAnalyze" onclick="runAnalyze()">Rodar análise (ritmo + estilo)</button></div>
      </div>`:"";
    v.innerHTML=`<div class="ref">
      <div class="panel">
        <h3>Colar link (YouTube · Instagram · TikTok · X · qualquer site)</h3>
        <div class="urlrow">
          <input id="url" placeholder="https://..." onkeydown="if(event.key==='Enter')fetchUrl()">
          <button class="btn" id="bFetch" onclick="fetchUrl()">Baixar</button>
        </div>
        <div class="hint">Usa yt-dlp. Links privados ou que exigem login podem falhar; nesse caso, faça upload.</div>
      </div>
      <div class="panel">
        <h3>Ou enviar um arquivo de vídeo</h3>
        <div class="drop" id="drop" onclick="$('#file').click()">
          Arraste um vídeo aqui ou clique para escolher<br><span class="hint">mp4, mov, webm, mkv…</span>
        </div>
        <input type="file" id="file" accept="video/*" style="display:none" onchange="uploadFile(this.files[0])">
      </div>
      ${player}
      <div class="panel" id="jobpanel" style="display:none">
        <h3>Progresso</h3><div class="log" id="joblog"></div>
      </div>
    </div>`;
    wireDrop(); pollJob(true);
    return;
  }
  if(TAB==="script"){
    const b=STATE.brief||{};
    const sel=(v,opts)=>opts.map(o=>`<option value="${o[0]}" ${v===o[0]?'selected':''}>${o[1]}</option>`).join("");
    v.innerHTML=`<div class="ref">
      <div class="panel">
        <h3>Modo roteiro puro: a AI cria tudo, sem vídeo de referência</h3>
        <div class="hint" style="margin-bottom:12px">Cole o roteiro. A AI deriva o shot list, o ritmo de corte e o estilo a partir do texto + dos presets abaixo. Não precisa de vídeo.</div>
        <textarea id="rot" class="big" placeholder="Cole aqui o roteiro / storyboard.&#10;Ex.:&#10;[0-3s] Abertura: tênis girando no ar, fundo concreto&#10;[3-6s] Close no cadarço amarrando sozinho&#10;[6-10s] Atleta dispara em câmera lenta...">${esc(b.roteiro||"")}</textarea>
      </div>
      <div class="panel">
        <h3>Direção criativa (opcional, guia o estilo)</h3>
        <textarea id="style" placeholder="Look/vibe: ex. teal-orange cinematográfico, energia urbana, luz dura...">${esc(b.style||"")}</textarea>
        <div class="urlrow" style="margin-top:12px">
          <select id="rhythm">${sel(b.rhythm||"auto",[["auto","Ritmo: auto (a AI decide)"],["frenetic","Frenético (cortes rápidos)"],["dynamic","Dinâmico"],["measured","Comedido"],["slow","Lento/contemplativo"]])}</select>
          <select id="aspect">${sel(b.aspect||"9:16",[["9:16","9:16 (reel/vertical)"],["16:9","16:9 (horizontal)"],["1:1","1:1 (quadrado)"]])}</select>
          <select id="genmode">${sel(b.genmode||"i2v",[["i2v","Stills → aprovar → animar (I2V)"],["t2v","Texto→vídeo direto (T2V)"]])}</select>
        </div>
        <div class="urlrow" style="margin-top:8px">
          <select id="image_model" title="modelo de imagem (stills)">${sel(b.image_model||"flux-schnell",IMG_MODELS)}</select>
          <select id="video_model" title="modelo de vídeo">${sel(b.video_model||"wan-480p",VID_MODELS)}</select>
        </div>
        <div class="hint" style="margin-top:8px">Dica de custo: rascunhe com <b>Wan/Hailuo</b> (baratos) e gere o <b>final no Seedance</b>. O custo do vídeo é sempre mostrado antes de gerar.</div>
        <div class="hint" style="margin-top:8px">I2V deixa você aprovar os frames antes de animar (recomendado). T2V é mais rápido, menos controle.</div>
      </div>
      <div class="panel">
        <button class="btn" id="bBrief" onclick="saveBrief()">Salvar brief</button>
        <span id="briefmsg" class="hint"></span>
        <div class="hint" style="margin-top:12px">
          Depois de salvar, peça ao Claude no chat: <b>"gera o vídeo do roteiro"</b>.
          O Claude usa o skill completo (Director Formula, anti-slop, modelos escolhidos),
          te mostra o custo estimado, e ao confirmar gera os stills e clipes aqui nas abas Stills/Clipes.
        </div>
      </div>
    </div>`;
    return;
  }
  if(TAB==="rhythm"){
    const r=STATE.rhythm;
    if(!r){v.innerHTML=`<div class="empty">Sem <code>saida/rhythm.json</code> ainda.<br>Rode a análise (aba Referência) ou gere a partir do Roteiro.</div>`;return;}
    const row=(k,val,num)=>val==null?"":`<div class="k">${k}</div><div class="v${num?' num':''}">${esc(val)}</div>`;
    v.innerHTML=`<div class="rhythm">
      <div class="panel">
        <span class="pill">camada A · ritmo</span>
        <div class="kv" style="margin-top:14px">
          ${row("Duração média (ASL)", r.asl!=null?r.asl+" s":null, true)}
          ${row("Classe de ritmo", r.rhythm_class)}
          ${row("Cortes", r.n_cuts, true)}
          ${row("Duração total", r.duration!=null?r.duration+" s":null, true)}
          ${row("Detector", r.detector)}
        </div>
      </div>
      <div class="panel">
        <span class="pill">camada B · estilo</span>
        <div class="kv" style="margin-top:14px">
          ${row("Movimento dominante", r.dominant_camera_movement)}
          ${row("Look", r.look)}
          ${row("Mood", r.mood)}
          ${row("Cápsula Seedance", r.seedance_style_capsule)}
        </div>
      </div></div>`;
    return;
  }
  if(TAB==="cost"){
    const sp=STATE.spend||{total_usd:0,entries:[]};
    const fmt=n=>"US$ "+Number(n||0).toFixed(2);
    const rows=(sp.entries||[]).slice().reverse().map(e=>`
      <div style="display:grid;grid-template-columns:1fr auto;gap:4px 16px;padding:12px 0;border-bottom:1px solid var(--line-soft)">
        <div><b style="font-weight:600">${esc(e.kind||'geração')}</b> <span class="hint" style="margin:0">· ${esc(e.model||'')}</span>
          <div class="hint" style="margin:2px 0 0">${esc(e.note||'')}${e.items?(' · '+e.items+' item(s)'):''}${e.when?(' · '+esc(e.when)):''}</div></div>
        <div class="v num" style="font-size:14px;text-align:right;white-space:nowrap">${fmt(e.usd)}</div>
      </div>`).join("");
    v.innerHTML=`<div class="ref" style="max-width:720px">
      <div class="panel">
        <h3>Gasto total no fal (este projeto)</h3>
        <div style="font:600 30px/1 var(--mono);color:var(--ok);margin:4px 0 2px">${fmt(sp.total_usd)}</div>
        <div class="hint">Cada geração de imagem ou vídeo que eu rodo é registrada aqui. Stills são baratos; vídeo (Seedance) é o que pesa.</div>
      </div>
      <div class="panel">
        <h3>Por pedido</h3>
        ${rows||'<div class="hint">Nenhum gasto ainda.</div>'}
      </div>
    </div>`;
    return;
  }
  const items = TAB==="stills"?STATE.stills:STATE.clips;
  const counts = TAB==="stills"?STATE.stills_counts:STATE.clips_counts;
  if(!items.length){v.innerHTML=`<div class="empty">Nenhum ${TAB==="stills"?"still":"clipe"} gerado ainda.</div>`;return;}
  const isClip=TAB==="clips";
  // após aprovar os stills, peça ao Claude pra animar (ele usa o skill + fal MCP)
  const toolbar = (TAB==="stills" && counts.approved>0)
    ? `<div class="hint" style="margin-bottom:12px">${counts.approved} still(s) aprovado(s). Peça ao Claude: <b>"anima os stills aprovados"</b> (ele mostra o custo antes e popula a aba Clipes).</div>`
    : "";
  const ar=(STATE.brief&&STATE.brief.aspect)||"9:16";   // adapta os cards ao formato do projeto
  const arCss=ar.replace(":","/"); const land=ar==="16:9";
  v.innerHTML=toolbar+sumLine(items,counts)+`<div class="grid ${isClip?'':'stills-grid'} ${land?'land':''}" style="margin-top:14px">`+items.map(it=>{
    const src=`/media?f=${encodeURIComponent(it.media||it.key)}`;
    const media=isClip
      ? `<video src="${src}" controls preload="metadata"></video>`
      : `<img src="${src}" loading="lazy" onclick="lightbox('${src}')">`;
    const reBtn=isClip?"":`<button class="re ${it.status==='regenerate'?'sel':''}" onclick="decide('${TAB}','${esc(it.key)}','regenerate',this)">↻ Regerar</button>`;
    const meta = (!isClip && it.clip_seconds!=null)
      ? `<div class="clipmeta"><span>${esc(it.image_model||'')}</span><span>~${it.clip_seconds}s · US$ ${Number(it.clip_usd).toFixed(2)} vídeo</span></div>` : "";
    const strip = (!isClip && it.versions && it.versions.length>1)
      ? `<div class="vstrip">`+it.versions.map(x=>`<img src="/media?f=${encodeURIComponent(x.media)}" title="v${x.v} · ${esc(x.model)}" class="${x.v===it.selected?'sel':''}" onclick="event.stopPropagation();selectVersion('${esc(it.key)}',${x.v})">`).join("")+`</div>` : "";
    const vbadge = (!isClip && it.n_versions) ? ` <span class="vbadge">v${it.selected}/${it.n_versions}</span>` : "";
    const iprompt = (!isClip && it.image_prompt)
      ? `<details class="vprompt"><summary>prompt da imagem (${esc(it.image_model||'modelo')})</summary><div>${esc(it.image_prompt)}</div></details>` : "";
    const vprompt = (!isClip && it.motion_prompt)
      ? `<details class="vprompt"><summary>prompt de vídeo</summary><div>${esc(it.motion_prompt)}</div></details>` : "";
    return `<div class="card ${isClip?'clip':'still'} ${it.status}" data-key="${esc(it.key)}">
      <div class="media" style="aspect-ratio:${arCss}">${media}</div>
      <div class="body">
        <div class="name">${esc(it.name)}${vbadge}</div>
        ${meta}
        ${strip}
        <div class="row">
          <button class="ok ${it.status==='approved'?'sel':''}" onclick="decide('${TAB}','${esc(it.key)}','approved',this)">✓ Aprovar</button>
          <button class="no ${it.status==='rejected'?'sel':''}" onclick="decide('${TAB}','${esc(it.key)}','rejected',this)">✗ Rejeitar</button>
          ${reBtn}
        </div>
        <textarea placeholder="nota (opcional)" onchange="note('${TAB}','${esc(it.key)}',this.value)">${esc(it.note)}</textarea>
        ${iprompt}
        ${vprompt}
      </div></div>`;
  }).join("")+`</div>`;
}
function lightbox(src){
  const lb=$("#lb"); $("#lbimg").src=src; lb.classList.add("on");
}
async function selectVersion(key,v){
  await fetch("/api/select-version",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({key,v})});
  await load();
}
async function decide(kind,key,status,btn){
  const card=btn.closest(".card");
  const note=card.querySelector("textarea").value;
  await fetch("/api/decision",{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({kind,key,status,note})});
  // atualiza estado local sem recarregar tudo
  const arr=kind==="stills"?STATE.stills:STATE.clips;
  const it=arr.find(x=>x.key===key); if(it)it.status=status;
  recount(kind); card.className="card "+(kind==="clips"?"clip ":"")+status;
  card.querySelectorAll(".row button").forEach(b=>b.classList.remove("sel"));
  btn.classList.add("sel");
}
async function note(kind,key,val){
  const arr=kind==="stills"?STATE.stills:STATE.clips;
  const it=arr.find(x=>x.key===key);
  await fetch("/api/decision",{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({kind,key,status:it?it.status:"pending",note:val})});
  if(it)it.note=val;
}
function recount(kind){
  const arr=kind==="stills"?STATE.stills:STATE.clips;
  const c={approved:0,rejected:0,regenerate:0,pending:0};
  arr.forEach(x=>c[x.status]=(c[x.status]||0)+1);
  if(kind==="stills"){STATE.stills_counts=c;$("#cs").textContent=`(${c.approved}/${arr.length})`;}
  else{STATE.clips_counts=c;$("#cc").textContent=`(${c.approved}/${arr.length})`;}
  if(($("#view").querySelector(".sum"))){
    const counts=c, items=arr;
    $("#view").querySelector(".sum").outerHTML=sumLine(items,counts);
  }
}
async function saveBrief(){
  const roteiro=$("#rot").value.trim();
  const msg=$("#briefmsg");
  if(!roteiro){msg.textContent="⚠ cole o roteiro primeiro";msg.className="hint err-txt";return;}
  const body={roteiro, style:$("#style").value.trim(), rhythm:$("#rhythm").value,
              aspect:$("#aspect").value, genmode:$("#genmode").value,
              image_model:$("#image_model").value, video_model:$("#video_model").value};
  const b=$("#bBrief"); b.disabled=true;
  const r=await fetch("/api/brief",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  b.disabled=false;
  if(r.ok){msg.textContent="✅ salvo em brief.json";msg.className="hint ok-txt";return true;}
  const e=await r.json();msg.textContent="❌ "+(e.error||"erro");msg.className="hint err-txt";return false;
}
async function fetchUrl(){
  const url=$("#url").value.trim(); if(!url)return;
  const b=$("#bFetch"); b.disabled=true; b.textContent="Baixando…";
  const r=await fetch("/api/fetch",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url})});
  if(!r.ok){const e=await r.json();alert(e.error||"erro");b.disabled=false;b.textContent="Baixar";return;}
  pollJob();
}
async function uploadFile(file){
  if(!file)return;
  const drop=$("#drop"); drop.textContent="Enviando "+file.name+"…";
  const r=await fetch("/api/upload",{method:"POST",headers:{"X-Filename":file.name},body:file});
  if(!r.ok){const e=await r.json();alert(e.error||"erro");drop.textContent="Falhou - tente outro arquivo";return;}
  await load(); // mostra o player
}
async function runAnalyze(){
  const b=$("#bAnalyze"); if(b){b.disabled=true;b.textContent="Analisando…";}
  const r=await fetch("/api/analyze",{method:"POST"});
  if(!r.ok){const e=await r.json();alert(e.error||"erro");if(b){b.disabled=false;}return;}
  pollJob();
}
function wireDrop(){
  const d=$("#drop"); if(!d)return;
  ["dragenter","dragover"].forEach(ev=>d.addEventListener(ev,e=>{e.preventDefault();d.classList.add("over");}));
  ["dragleave","drop"].forEach(ev=>d.addEventListener(ev,e=>{e.preventDefault();d.classList.remove("over");}));
  d.addEventListener("drop",e=>{if(e.dataTransfer.files[0])uploadFile(e.dataTransfer.files[0]);});
}
async function pollJob(silent){
  const j=await (await fetch("/api/job")).json();
  const panel=$("#jobpanel"), log=$("#joblog");
  if(!j.kind && silent) return;        // nunca rodou nada ainda
  if(panel){panel.style.display="block"; log.textContent=j.log||""; log.scrollTop=log.scrollHeight;}
  if(j.running){
    if(JOBTIMER)clearTimeout(JOBTIMER);
    JOBTIMER=setTimeout(()=>pollJob(),1200);
  }else if(j.done){
    if(j.error){if(log)log.textContent+="\n❌ "+j.error;}
    else{if(log)log.textContent+="\n✅ concluído";}
    await load();  // atualiza referência / ritmo / abas
    if(TAB==="ref"){const bf=$("#bFetch");if(bf){bf.disabled=false;bf.textContent="Baixar";}}
  }
}
document.querySelectorAll(".tabs button").forEach(b=>b.onclick=()=>{
  TAB=b.dataset.t;
  document.querySelectorAll(".tabs button").forEach(x=>x.classList.remove("on"));
  b.classList.add("on"); render();
});
load();
setInterval(()=>load(true), 5000); // re-scan a cada 5s pra pegar arquivos novos
</script>
</body></html>"""


def main():
    global ROOT
    ap = argparse.ArgumentParser(description="Dashboard web de aprovação do reel-style-clone.")
    ap.add_argument("--root", default=".", help="pasta do projeto (contém stills/, clipes_seedance/, saida/)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="não abrir o navegador automaticamente")
    args = ap.parse_args()
    ROOT = os.path.abspath(args.root)
    url = f"http://localhost:{args.port}"
    print(f"[approval-ui] root: {ROOT}")
    print(f"[approval-ui] servindo em {url}  (Ctrl+C para parar)")
    print(f"[approval-ui] decisões salvas em {os.path.join(ROOT, APPROVALS)}")
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
