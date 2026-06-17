# Reel Studio — pipeline de geração de reels com aprovação visual

Pipeline para criar reels (estilo a partir de roteiro **ou** clonado de um vídeo de referência):
analisa ritmo/estilo → escreve prompts (Director Formula + anti-slop) → gera **stills** (fal: Seedream/Flux/etc.) →
você aprova num **dashboard web** → anima no Seedance. Custo de vídeo sempre confirmado antes.

> Imagens/vídeos gerados **não** estão versionados (são regeráveis — veja `.gitignore`). O repo traz o **código + roteiros + configs**.

## Estrutura

```
reel-style-clone/        # o "motor" (skill): dashboard + prompt engineering + scripts
  scripts/approval_ui.py # dashboard web de input + aprovação (stdlib, sem deps)
  SKILL.md, references/  # Director Formula, anti-slop, guias Seedance/i2v
the-force-reel/          # projeto 9:16 (estética minimalista premium)
ref-8162c8af/            # projeto 16:9 (clone de um vídeo de arte imersiva)
  gen_stills.py          # gera os stills do projeto (versionado por plano)
  brief.json, saida/*    # roteiro/shotlist, ritmo, style guide
```

## Rodar em outra máquina

### 1. Pré-requisitos
- **Claude Code** instalado
- **Python 3.10+** e **ffmpeg** no PATH
- (opcional) **Docker** — só se for usar o Midjourney via proxy

### 2. Instalar o skill no Claude Code
Copie a pasta do motor para a pasta de skills do Claude Code:
```bash
cp -r reel-style-clone ~/.claude/skills/reel-style-clone
# (no Windows: copie para C:\Users\<voce>\.claude\skills\reel-style-clone)
```

### 3. Dependências Python
```bash
pip install --user "scenedetect[opencv]>=0.7" opencv-python-headless google-genai yt-dlp
```

### 4. Chaves de API (variáveis de ambiente)
```bash
export FAL_KEY="seu_fal_key"           # fal.ai (gera imagem/vídeo)
export GEMINI_API_KEY="sua_gemini_key" # análise de estilo (vídeo de referência)
```
(No Windows: `setx FAL_KEY "..."` e `setx GEMINI_API_KEY "..."`.)

### 5. (Opcional) Outras skills de imagem/design
```bash
npx skills add https://github.com/Leonxlnx/taste-skill
```

### 6. (Opcional) fal MCP — pra gerar pelo chat do Claude
```bash
claude mcp add fal-ai -e FAL_KEY=seu_fal_key -- npx -y fal-ai-mcp
```

## Usar

**Dashboard (input + aprovação):**
```bash
FAL_KEY=... GEMINI_API_KEY=... python reel-style-clone/scripts/approval_ui.py --root the-force-reel
# abre http://localhost:8765
```

**Gerar os stills de um projeto** (versão nova por plano, não sobrescreve):
```bash
cd the-force-reel
FAL_KEY=... python gen_stills.py                 # rascunho barato (schnell)
FAL_KEY=... python gen_stills.py --model seedream # qualidade
FAL_KEY=... python gen_stills.py --only 3,5       # planos específicos
```

**Novo projeto a partir de um vídeo de referência:** extraia frames + rode `analyze_rhythm.py`,
monte o `saida/shotlist.json`, ajuste o `gen_stills.py` (aspect/modelo) e gere.

## Custos (referência fal, jun/2026)
- Imagem: Flux schnell ~US$0,003 · Flux dev ~US$0,025 · Seedream v4 ~US$0,03 · Flux Pro Ultra US$0,06
- Vídeo Seedance 2.0: 720p ~US$0,89/s · 480p ~US$0,45/s · (Wan 2.2 480p ~US$0,04/s pra rascunho)

Vídeo é o que pesa — gere rascunho barato (Wan) e o final só nos planos aprovados.
