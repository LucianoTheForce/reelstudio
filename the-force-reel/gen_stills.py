#!/usr/bin/env python3
"""Gera stills do shotlist via fal, com VERSIONAMENTO por plano (imagem-mãe).

Cada geração cria uma versão nova em stills/<label>/vN.png (não sobrescreve) e
registra em versions.json. A versão recém-gerada vira a selecionada.

Uso:
  python gen_stills.py                      # rascunho barato (schnell), todos os planos
  python gen_stills.py --model ultra        # qualidade final (flux-pro ultra)
  python gen_stills.py --only 3,5           # só alguns planos
  python gen_stills.py --model ultra --only 1
"""
import argparse, json, os, time, urllib.request, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
KEY = os.environ["FAL_KEY"]
H = {"Authorization": f"Key {KEY}", "Content-Type": "application/json"}
STYLE_SUFFIX = (", minimalist premium design, raw stone, brushed stainless steel, polished concrete, "
                "off-white and grey palette, quiet luxury, 2027 design trends, invisible high technology, "
                "refined and restrained, nothing tacky, analog, by Ryan McGinley")

MODELS = {
    "schnell":  {"id": "fal-ai/flux/schnell",       "label": "Flux schnell", "cost": 0.003, "kind": "size"},
    "dev":      {"id": "fal-ai/flux/dev",           "label": "Flux dev",     "cost": 0.025, "kind": "size"},
    "ultra":    {"id": "fal-ai/flux-pro/v1.1-ultra", "label": "Flux Pro Ultra","cost": 0.06, "kind": "ultra"},
    "seedream": {"id": "fal-ai/bytedance/seedream/v4/text-to-image", "label": "Seedream v4", "cost": 0.03, "kind": "seedream"},
    "nano":     {"id": "fal-ai/nano-banana",        "label": "Nano Banana",  "cost": 0.04, "kind": "nano"},
}


def http(m, u, d=None):
    b = json.dumps(d).encode() if d is not None else None
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, data=b, method=m, headers=H), timeout=180).read())


def generate(model, prompt):
    spec = MODELS[model]
    if spec["kind"] == "ultra":
        payload = {"prompt": prompt, "aspect_ratio": "9:16", "num_images": 1, "raw": True, "output_format": "jpeg"}
    elif spec["kind"] == "seedream":
        payload = {"prompt": prompt, "image_size": {"width": 1152, "height": 2048}, "num_images": 1}
    elif spec["kind"] == "nano":
        payload = {"prompt": prompt, "num_images": 1, "aspect_ratio": "9:16"}
    else:
        payload = {"prompt": prompt, "image_size": "portrait_16_9", "num_images": 1}
    sub = http("POST", f"https://queue.fal.run/{spec['id']}", payload)
    ru = sub["response_url"]
    while http("GET", ru + "/status")["status"] != "COMPLETED":
        time.sleep(2)
    return http("GET", ru)["images"][0]["url"]


def load(p, default):
    fp = os.path.join(ROOT, p)
    return json.load(open(fp, encoding="utf-8")) if os.path.exists(fp) else default


def save(p, obj):
    json.dump(obj, open(os.path.join(ROOT, p), "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="schnell", choices=list(MODELS))
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    spec = MODELS[a.model]
    only = {int(x) for x in a.only.split(",") if x.strip()} if a.only else None
    sl = load("saida/shotlist.json", {"shots": []})
    ver = load("versions.json", {})
    n_gen = 0
    for sh in sl["shots"]:
        if only and sh["id"] not in only:
            continue
        key = sh["label"]
        d = os.path.join(ROOT, "stills", key)
        os.makedirs(d, exist_ok=True)
        slot = ver.get(key, {"selected": 0, "versions": []})
        vn = len(slot["versions"]) + 1
        full_prompt = sh["still_prompt"] + STYLE_SUFFIX
        print(f"[{a.model}] shot {sh['id']} {key} -> v{vn} ...", flush=True)
        url = generate(a.model, full_prompt)
        fname = f"stills/{key}/v{vn}.png"
        urllib.request.urlretrieve(url, os.path.join(ROOT, fname))
        slot["versions"].append({"v": vn, "file": fname, "url": url, "model": spec["label"],
                                 "prompt": full_prompt, "when": datetime.date.today().isoformat()})
        slot["selected"] = vn                       # versão nova vira a selecionada
        ver[key] = slot
        # mantém o shotlist apontando pra versão selecionada (usada na animação)
        sh["still_file"] = fname
        sh["still_url"] = url
        save("versions.json", ver)
        save("saida/shotlist.json", sl)
        print(f"  ok -> {fname}", flush=True)
        n_gen += 1
    if n_gen:
        _log_spend("stills", spec["label"], n_gen, round(n_gen * spec["cost"], 2),
                   f"{n_gen} versão(ões)" + (f" shots {a.only}" if only else " (todos)"))
    print("DONE")


def _log_spend(kind, model, items, usd, note):
    sp = load("spend.json", {"total_usd": 0, "entries": []})
    sp["entries"].append({"kind": kind, "model": model, "items": items, "usd": usd,
                          "when": datetime.date.today().isoformat(), "note": note})
    sp["total_usd"] = round(sum(e["usd"] for e in sp["entries"]), 2)
    save("spend.json", sp)
    print(f"[spend] +US${usd} (total US${sp['total_usd']})")


if __name__ == "__main__":
    main()
