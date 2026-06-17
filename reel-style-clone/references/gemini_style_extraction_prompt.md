# Prompt de extração de estilo (Gemini)

Este é o prompt usado em `scripts/extract_style.py`. Edite aqui para calibrar o que o
Gemini observa. O script pede `response_mime_type="application/json"`, então o modelo
deve devolver só o objeto JSON.

## Filosofia
Separe **estilo** em camadas independentes. O usuário quer reproduzir a **edição e o
movimento**, não só cor. Por isso o prompt força o modelo a olhar primeiro pra
*movimento de câmera* e *lógica de montagem*, e só depois pro *look*.

## Camadas pedidas
- `movement` — gramática de movimento de câmera (o quê se move, como, por quê)
- `narrative` — estrutura, progressão de planos, lógica de corte, arco de energia
- `rhythm_feel` — percepção qualitativa do ritmo (complementa o `rhythm.json` objetivo)
- `mood` — tom emocional + atmosfera
- `look` — paleta (hex), luz, lente, grain, color grade
- `seedance_style_capsule` — frase compacta pronta pro prompt do Seedance

## Como o output é usado
- `look` + `mood` + `movement.dominant_camera_movement` → injetados em TODOS os prompts de shot
- `seedance_style_capsule` → colada no campo `[lighting/style]` da estrutura do Seedance
- `rhythm_feel` → cruzada com o `rhythm.json` (objetivo) pra decidir o ASL alvo

## Dica de calibração
Quanto mais você pedir vocabulário técnico real (lente, film stock, tipo de movimento,
motivação do corte), melhor a descrição — o Gemini tem amplo conhecimento de
cinematografia e história do cinema. Ancorar em referências concretas ("aesthetic à la
New Hollywood: desaturated warm tones, shallow DoF, slight grain") aumenta a fidelidade.

> O texto exato do prompt vive em `scripts/extract_style.py` (constante `PROMPT`).
> Mantenha as duas cópias em sincronia se editar.
