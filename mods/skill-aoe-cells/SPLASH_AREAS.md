# Áreas de efeito (SplashArea) — rAthena RE

Confirmado diretamente de `db/re/skill_db.yml`.

## Convenção

- `Area` no DB é o **raio** da área quadrada.
- Lado do quadrado = `2 * Area + 1`.
- Exemplo: `Area: 3` → 7×7 células.

## Distribuição

| Raio (Area) | Lado | Qtd de skills |
|---|---|---|
| -1, 4, 5, 6, 7 | -1, 9, 11, 13, 15 | 1 |
| -1, 3, 4, 5, 6 | -1, 7, 9, 11, 13 | 1 |
| 0, 1, 2, 3 | 1, 3, 5, 7 | 1 |
| 1 | 3 | 1 |
| 1, 2 | 3, 5 | 21 |
| 1, 2, 3 | 3, 5, 7 | 43 |
| 1, 2, 3, 4 | 3, 5, 7, 9 | 10 |
| 1, 2, 3, 4, 5 | 3, 5, 7, 9, 11 | 7 |
| 2 | 5 | 4 |
| 2, 4 | 5, 9 | 1 |
| 2, 3 | 5, 7 | 37 |
| 2, 12 | 5, 25 | 1 |
| 2, 3, 4 | 5, 7, 9 | 22 |
| 2, 3, 4, 5 | 5, 7, 9, 11 | 1 |
| 2, 5, 8, 11, 14 | 5, 11, 17, 23, 29 | 20 |
| 2, 3, 4, 5, 6 | 5, 7, 9, 11, 13 | 5 |
| 3 | 7 | 6 |
| 3, 16 | 7, 33 | 1 |
| 3, 5 | 7, 11 | 1 |
| 3, 4 | 7, 9 | 8 |
| 3, 4, 5 | 7, 9, 11 | 6 |
| 3, 7, 15 | 7, 15, 31 | 3 |
| 3, 4, 5, 6 | 7, 9, 11, 13 | 2 |
| 3, 5, 7, 11, 13 | 7, 11, 15, 23, 27 | 1 |
| 3, 5, 7, 9, 11 | 7, 11, 15, 19, 23 | 1 |
| 3, 4, 5, 6, 7 | 7, 9, 11, 13, 15 | 3 |
| 4 | 9 | 1 |
| 4, 5 | 9, 11 | 3 |
| 4, 5, 6 | 9, 11, 13 | 2 |
| 4, 5, 6, 7, 8 | 9, 11, 13, 15, 17 | 1 |
| 5 | 11 | 1 |
| 5, 6 | 11, 13 | 2 |
| 5, 6, 7 | 11, 13, 15 | 7 |
| 5, 8, 11, 13 | 11, 17, 23, 27 | 1 |
| 5, 7, 9, 11, 13 | 11, 15, 19, 23, 27 | 3 |
| 5, 6, 7, 8, 9 | 11, 13, 15, 17, 19 | 5 |
| 6 | 13 | 1 |
| 7, 15 | 15, 31 | 1 |
| 7, 8, 9, 10, 11 | 15, 17, 19, 21, 23 | 8 |
| 9, 10, 11, 12, 13 | 19, 21, 23, 25, 27 | 1 |

## Skills com preview customizado

| Skill | Id | SplashArea (raio) | Unit.Range | Área desenhada |
|---|---|---|---|---|
| WZ_METEOR | 83 | 3, 16 | 3 | 7, 33 células |
| SU_CN_METEOR | 5028 | - | 3 | - células |
| SU_CN_METEOR2 | 5042 | - | 3 | - células |
| NPC_RAINOFMETEOR | 769 | 1, 2, 3, 4, 5 | 3 | 3, 5, 7, 9, 11 células |
| AG_VIOLENT_QUAKE | 5218 | 3, 4 | L1=3, L2=3, L3=4, L4=4, L5=4 | 7, 9 células |
| AG_VIOLENT_QUAKE_ATK | 5219 | - | 3 | h, e, r, d, a, d, o,  , d, o,  , p, a, i células |
| AG_ALL_BLOOM | 5222 | 3, 4 | L1=3, L2=3, L3=4, L4=4, L5=4 | 7, 9 células |
| AG_ALL_BLOOM_ATK | 5223 | - | 3 | h, e, r, d, a, d, o,  , d, o,  , p, a, i células |
| AG_ALL_BLOOM_ATK2 | 5224 | - | L1=3, L2=3, L3=4, L4=4, L5=4 | h, e, r, d, a, d, o,  , d, o,  , p, a, i células |

## Notas

- O servidor envia `Unit.Range` da skill **pai** no packet `0x0B81`.
- Chuva de Meteoros: `Unit.Range = 3` → cada impacto desenha 7×7.
- Abalo Sísmico: `Unit.Range = 3` (níveis 1–2) ou `4` (níveis 3–5) → 7×7 ou 9×9.
- `SplashArea` define onde as coordenadas são sorteadas; `Unit.Range` define o tamanho da área de dano de cada impacto.
- `GN_CRAZYWEED_ATK` usa timers, não skill units, e fica fora do preview.
