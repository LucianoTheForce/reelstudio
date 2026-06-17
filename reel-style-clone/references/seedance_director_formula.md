# Seedance — Director Formula (fórmula de prompt)

> Destilado de github.com/Emily2040/seedance-2.0 (MIT) e adaptado ao pipeline reel-style-clone.
> Substitui/expande a estrutura antiga. Trate o prompt como um **brief de filmagem curto**:
> diga o que muda na tela, o que a câmera faz, o que a luz e o som contribuem, e o que deve ficar estável.

## Fórmula

`Subject + Action + Scene + Camera + Lighting/Style + Audio + Constraints`

Coloque **subject + action primeiro** (as primeiras cláusulas definem a hierarquia do plano).
Não force todo slot se uma referência (still/vídeo) já mostra a informação.

| Slot | Pra quê | Padrão pronto |
|---|---|---|
| Subject | A âncora que o modelo deve rastrear | `frasco de cerâmica em acrílico preto, rótulo preservado` |
| Action | A mudança visível | `condensação se forma e escorre pelo vidro em 5s` |
| Scene | Só o que NÃO está nas referências | `bancada de cozinha com chuva ao fundo, foco raso` |
| Camera | UM movimento primário com endpoint | `dolly-in lento de plano médio a macro do rótulo` |
| Lighting/Style | Luz física + linguagem visual segura | `key quente à esquerda, rim azul frio, realismo comercial` |
| **Audio** ⭐ | Cama ambiente, SFX, diálogo ou silêncio (Seedance 2.0 = áudio nativo) | `Som: room tone baixo, chime de vidro no frame final` |
| Constraints | Preservação e exclusões | `não alterar logo, forma, rótulo ou geometria da tampa` |

## Mode Gate — escolha o modo ANTES de escrever

| Modo | Prioridade ao escrever | Erro comum | Correção |
|---|---|---|---|
| **T2V** | monta o plano todo em camadas compactas | eventos demais num clipe | um beat visível + um endpoint |
| **I2V** | preserva identidade visível; adiciona movimento | re-descrever a imagem até dar drift | `preserve [Image1] exatamente`; só mudanças dinâmicas |
| **V2V** | transfere movimento/câmera/timing | copiar identidade não autorizada | use refs próprias; restrinja o papel transferido |
| **R2V** | atribui papel separado a cada asset | uma ref controlando identidade+pose+cena+estilo | divida papéis ou priorize o principal |
| **FLF2V** | vai do primeiro ao último frame | tratar último frame como mood vago | `[Image2]` é o alvo visual final |

## Camera Contract (mapeia o `movement.dominant_camera_movement` do style_guide.json)

Declare: **escala de plano, ângulo, movimento, velocidade, relação com o sujeito, endpoint.**
A frase deve ser fisicamente possível e amarrada à ação do sujeito.

- Realização emocional → `dolly-in lento de PM a PP enquanto o personagem abaixa o envelope`
- Reveal de produto → `slider controlado de silhueta a hero 3/4, terminando no rótulo`
- Instabilidade → `handheld sutil de ombro, leve balanço, sujeito centralizado`
- Detalhe de precisão → `macro travado, foco nas engrenagens enquanto o ponteiro dá um tique`

Evite empilhar movimentos que brigam (drone + dolly + handheld + orbit no mesmo plano de 5s).
Pra copiar um movimento específico: `[Video1] controla só o ritmo de câmera; não transferir performer, sala, logo ou identidade`.

## Timing — estrutura de três beats (para cortes internos `[0-3s]`)

`0-2s: chama de vela parada; 2-4s: porta abre e a chama curva; 4-6s: rastro de fumaça sobe pro corredor`
Quando o som conduz: pareie cada mudança visível com 1 beat/SFX (`clique da porta em 2s, pulso de luz no downbeat`).

## Antes de finalizar
1. **Anti-slop pass** — rode `[ref:anti-slop-lexicon]`; remova boosters vazios (`cinematic`, `8K`, `epic`, `masterpiece`).
2. Self-check: um sujeito principal, uma ação principal, um movimento de câmera, luz física, som intencional.
3. Para I2V (animar stills aprovados): siga `[ref:i2v-guide]` (Hold mode vs React mode).
