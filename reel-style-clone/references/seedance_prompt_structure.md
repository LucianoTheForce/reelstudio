# Estrutura de prompt do Seedance 2.0 (referência rápida)

Use isto na Fase 2 (roteiro → prompts). Consolidado da documentação e dos repositórios
`awesome-seedance` da comunidade.

## Estrutura canônica (text-to-video)
```
[Shot type], [subject], [main action], [camera movement], [scene/background],
[lighting/style], [quality controls], [negative constraints]
```
Alvo: ~60–100 palavras, UMA instrução primária de câmera, descrição explícita de luz.

Framework "director-style" equivalente:
`Subject + Action → Camera → Audio → Transitions` + fechamento técnico
(resolução, aspect ratio, duração).

## Timestamps = cortes (técnica de maior alavancagem)
Marcadores como `[0-3s]`, `[3-7s]`, `(00:00-00:05)` dentro do campo de ação são tratados
como **instruções editoriais de corte**, não como rótulos. Pareie cada timestamp com
Visuals + Action + Details daquele plano. Use os timecodes do seu roteiro aqui.

## Modos
- **text-to-video** — gera do zero a partir do prompt completo.
- **image-to-video** — anima uma imagem enviada. **Foque em movimento + câmera; NÃO
  re-descreva a imagem.**
- **reference-to-video** — o endpoint mais flexível: até 12 arquivos (≤9 imagens, ≤3
  vídeos, ≤3 áudios) tecidos num único output.

## Sistema @-reference
Cada arquivo enviado recebe um identificador; você o chama no prompt:
- `@Image1 as the first frame` — primeiro frame da cena
- `Reference @Video1 for camera movement` — herda linguagem de câmera/movimento
- `Use @Audio1 for background music` — trilha/ritmo
- **Style transfer:** `Apply the visual style of @Video1 to @Image1`
- **Consistência:** `maintain character appearance exactly consistent with @Image1`

Regra de ouro: **diga sempre qual atributo extrair de qual arquivo** (movimento?
identidade? câmera? ritmo? luz?). Sem isso, o modelo mistura atributos de forma imprevisível.

## Endpoints (via fal)
- `bytedance/seedance-2.0/image-to-video` — animar um still
- `bytedance/seedance-2.0/reference-to-video` — multimodal (imagens+vídeos+áudio)
- parâmetros típicos: `prompt`, `image_urls`, `video_urls`, `audio_urls`,
  `resolution` ("720p"), `duration` ("auto" ou 4–15s), `aspect_ratio` ("auto" ou "9:16")

## Repositórios de prompt (few-shot pro agente)
- `EvoLinkAI/awesome-seedance-2-guide` — sintaxe @-reference oficial documentada
- `YouMind-OpenLab/awesome-seedance-2-prompts` — 2000+ prompts (cinematic/ads/UGC)
- `weshopai/awesome-Seedance-2.0-prompt` — foco em API + pipelines
- `divolleggett/awesome-seedance-2-prompts` — controle de câmera cinematográfico

> Carregue 3–5 exemplos de um desses repos no contexto do agente como few-shot
> antes de gerar os prompts do seu roteiro.
