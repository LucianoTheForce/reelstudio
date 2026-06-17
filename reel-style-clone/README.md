# reel-style-clone

Trilho de análise de um pipeline agêntico que **clona o estilo e a edição** de um vídeo
de referência pra gerar um vídeo novo no Seedance — reproduzindo não só o look, mas o
**ritmo de corte, o movimento de câmera e a lógica de montagem**.

## A virada conceitual

"Estilo" são **duas camadas** que vão pra **dois lugares**:

- **Camada A — gramática editorial** (ritmo, cortes, ASL): se **mede** com PySceneDetect.
  Vira a **timeline de montagem** (EDL). Não tem a ver com o Seedance.
- **Camada B — gramática semântica** (movimento, narrativa, mood, look): se **descreve**
  com Gemini. Vira **prompt do Seedance** (alimenta a geração de cada clipe).

O Seedance gera *planos*; a *edição* é uma camada separada. Por isso dois trilhos.

## Instalação

```bash
pip install -r requirements.txt
export GEMINI_API_KEY="sua_chave"
```
Para a junção: **DaVinci Resolve** instalado e aberto, com
`Preferences > System > General > External scripting using = Local`.
(O módulo de scripting vem com o Resolve; não é pip.)

## Quickstart (fim a fim)

```bash
# 1) CAMADA A — mede o ritmo de edição do vídeo de referência
python scripts/analyze_rhythm.py --input ref.mp4 --out ./saida
#    → saida/rhythm.json, saida/rhythm.edl, saida/rhythm_stats.csv

# 2) CAMADA B — descreve o estilo (movimento/narrativa/mood/look) via Gemini
python scripts/extract_style.py --input ref.mp4 --out ./saida
#    → saida/style_guide.json

# 3) (no Claude Code) roteiro → prompts Seedance, injetando style_guide.json
#    → gate de aprovação dos stills → Seedance gera os clipes
#    → salve em ./clipes_seedance como 001_*.mp4, 002_*.mp4 ...

# 4) JUNÇÃO — remonta os clipes no ritmo extraído (Resolve aberto)
python scripts/assemble_timeline.py --rhythm ./saida/rhythm.json \
    --clips ./clipes_seedance --timeline "Reel_Relancamento"
```

## O que cada script faz

| Script | Camada | Entrada | Saída |
|---|---|---|---|
| `analyze_rhythm.py` | A (objetiva) | vídeo ref | `rhythm.json` + `rhythm.edl` + CSV |
| `extract_style.py` | B (interpretativa) | vídeo ref | `style_guide.json` |
| `assemble_timeline.py` | junção | clipes + `rhythm.json` | timeline no DaVinci Resolve |

## Como plugar no Claude Code

Copie a pasta pra `~/.claude/skills/reel-style-clone/` (ou `.claude/skills/` do projeto).
O `SKILL.md` orquestra: análise → roteiro→prompts → gate de stills → Seedance → junção.
Dispara quando você manda um vídeo de referência + intenção de reproduzir estilo/edição.

## Ajustes de detecção (camada A)

- `--detector adaptive` (default): robusto a movimento de câmera. `--detector content`: cortes secos.
- `--threshold`: adaptive ~3.0, content ~27.0. Suba se pegar cortes demais; baixe se pegar de menos.
- O `rhythm_class` (frenetic/dynamic/measured/slow) sai do ASL e serve de alvo de ritmo.

## Dois caminhos pro movimento

1. **Descrever** (Gemini → `style_guide.json` → prompt): consistente entre shots, controlável.
2. **Passar o vídeo** pro Seedance como `@Video1`: fiel ao movimento original, menos controlável.

Combine: descrição como base + `@Video1` nos shots que copiam um movimento específico.

## Caveats

- Confirme a string do modelo Gemini (`--model`); o tier Pro descreve cinematografia melhor.
- `assemble_timeline.py`: Resolve aberto + scripting Local (Studio p/ rodar headless).
- Clipe mais curto que o slot → usado inteiro (slot encolhe). Gere com folga de duração.
- Alternativa sem API: importe `saida/rhythm.edl` direto no DaVinci (File > Import > Timeline).
