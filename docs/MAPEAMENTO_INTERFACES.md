# Mapa de Interfaces do Cliente — Ragexe 2026-02-19

Documento de referência para modernização da interface via plugin. Cobra todas as
áreas sob `Source/UI/`, além dos pontos de orquestração em `Source/Client/Mode/`.

## Sumário

1. [Visão geral e convenções](#1-visão-geral-e-convenções)
2. [Arquitetura da interface](#2-arquitetura-da-interface)
3. [Fluxo login → jogo](#3-fluxo-login--jogo)
4. [Login e criação de personagem](#4-login-e-criação-de-personagem)
5. [Fila de entrada](#5-fila-de-entrada)
6. [HUD e personagem](#6-hud-e-personagem)
7. [Itens, equipamento, runas e comércio](#7-itens-equipamento-e-comércio)
8. [Social: party, guilda, clã e chat](#8-social-party-guilda-clã-e-chat)
9. [Mundo: navegação, quests e informação](#9-mundo-navegação-quests-e-informação)
10. [Configurações, eventos e sistemas](#10-configurações-eventos-e-sistemas)
11. [Diálogos e janelas utilitárias](#11-diálogos-e-janelas-utilitárias)
12. [Aceitações e anti-macro](#12-aceitações-e-anti-macro)
13. [Controles reutilizáveis](#13-controles-reutilizáveis)
14. [Pontos de extensão para plugin](#14-pontos-de-extensão-para-plugin)

---

## 1. Visão geral e convenções

Todos os caminhos são relativos à raiz do repositório. Classificação usada nas tabelas:

- **[J]** janela voltada ao jogador — aparece em algum momento da experiência normal.
- **[C]** controle/auxiliar — botão, lista, fundo ou estrutura usada dentro de uma janela.
- **[D]** diálogo interno — usado pelo motor para avisos, espera ou fluxos técnicos.

Quando a implementação está concentrada em uma "unit de despejo" (por exemplo
`Source/UI/Acceptance/UIChooseSellBuyWnd.cpp` contém métodos de classes declaradas em
outros diretórios), isso é indicado explicitamente na coluna de arquivos.

---

## 2. Arquitetura da interface

### Gerenciador e ciclo de vida

Não existe `g_uiWndMgr` nem `CUIWindowMgr`. O gerenciador real é `UIWindowMgr`,
exposto como o global **`g_windowMgr`** (`Source/UI/Window/UIWindowMgr.cpp:297`,
declarado em `UIWindowMgr.h:814`). A classe com moldura/skin é `CUIFrameWnd`
(`Source/UI/Window/FrameSkin.h:9`), derivada de `UIFrameWnd`, que por sua vez deriva
de `UIWindow` (`UIWindow.h:18`) — a base de todo elemento de UI, com ciclo virtual
completo (`Resize`, `Show`, `OnCreate`, `OnInit`, `OnDestroy`, `OnProcess`, `Paint`,
`OnRun`, `OnSize`, `OnLBtnDown`, `OnMouseMove`, `OnLBtnUp`, `OnWheel`, `SendMsg`,
`Update`, `HitTest`, `ApplySkin`).

| Responsabilidade | Onde |
|---|---|
| Construtor (`ResetWindows()` + `InitializeWindowPolicy()`) | `UIWindowMgr.cpp:860` |
| `ResetWindows()` — zera ponteiros e o mapa `windows` | `UIWindowMgr.cpp:640` |
| `LookupWindow(WindowId)` — devolve os ponteiros de HUD | `UIWindowMgr.cpp:546` |
| **`EnsureWindow(int id)` — factory central, criação sob demanda** | `UIWindowMgr.cpp:4639` |
| `CreateLayoutWindow(int id)` — janelas com layout vindo de Lua | `UIWindowFactory.cpp:20` |
| `CloseWindow(int id)` — salva retângulo, respeita modais | `UIWindowMgr.cpp:2700` |
| `DrawWindows()` — itera overlays/rendered, desenha e faz `FlushPrimitives` | `UIWindowMgr.cpp:316` |
| `DrawLoginOverlay()` — overlay da tela de login | `UIWindowMgr.cpp:2307` |
| `UpdateFrameWindows()` — `OnProcess()` em todas as janelas | `WindowFrameUpdate.cpp:12` |
| `Shutdown()` — destrói janelas e chama `ResetWindows()` | `UIWindowMgr.cpp:930` |
| Foco (`SetFocus`, `FocusFirst/Last/Next/Previous`) | `UIWindowMgr.h:762-768` |
| Ordem/z-order (`BringToFront`, `RemoveOrder`) | `FrameFocus.cpp:27,53,68` |
| Modais (`RunModal`, `Confirm`, `RestoreInput`) | `WindowDialogs.cpp:285,150,120` |
| Persistência de posição (`LoadUIRectInfo`, `SaveUIRectInfo`) | `WindowMgrState.cpp:217`, `UIWindowMgr.h:666` |
| Enum de IDs (`WID_BASICINFOWND=0` … `WID_WAITDBSAVEWND=10024`) | `WindowId.h:4-259` |
| Mensagens `UIM_*` e `UM_*` | `UIEnums.h:378-392` e `UIEnums.h:4+` |

`UIWindowMgr::EnsureWindow()` é o único ponto por onde passam todas as janelas
criadas sob demanda: o `switch (id)` começa em `:4679`, o `default` (`:7384-7395`)
consulta `CUIRegisterMgr::IsRegistered(id)` e chama `Create(id)`, e o final
(`:7398-7406`) grava em `windows[(WindowId)id]` e promove a janela.

### Registro de fábricas

`CUIRegisterMgr : Singleton<CUIRegisterMgr>` (`UIRegisterMgr.h:10`, instância em
`FrameSkin.cpp:17`) registra fábricas por ID:

- `Register` — `UIControl.cpp:3457`
- `Create` — `UIControl.cpp:3469` (chama `SetId`, `Initialize`, `RefreshSkinColors`)
- `Load` — `UIControl.cpp:3505` (lê `savedata\UIInfo.lua` e extrai posição/tamanho)
- `SaveTemporary` — `UIControl.cpp:3420` (escreve `savedata\UIInfo.temp` em Base64)

As janelas com IDs 10001..10033 se registram por inicializadores estáticos — por
exemplo `Source/UI/GameSettings/GameSettingsUI.cpp:2022-2026` (ID 10014) e
`Source/UI/Quest/UIRenewQuestUI.cpp:1254-1258` (ID 10008). Startup em
`Launcher.cpp:1231` (`CUIRegisterMgr::Load()`); HUD montada em
`GameMode.cpp:7240-7289` (`InitializeState()` → `EnsureWindow(WID_BASICINFOWND)`
em `:7261`).

### Skins — o "mod de aparência" nativo

Não há sistema de mods de UI dentro do cliente; a aparência é trocada por pacotes
em `.\skin\`:

- `CSkinMgr` / `g_skinInfo` — `Source/Contents/Skin/SkinMgr.h:13`, `SkinMgr.cpp:8`
- `Refresh()` — `SkinCatalog.cpp:16` varre `.\skin\*.*`; prefixos `..\..\skin\` (`:10`)
- `Select()` — `SkinInfo.cpp:18` troca o índice e limpa o cache de texturas
- `Prepare()` — `SkinInfo.cpp:58` descompacta o ZIP para `_tmpskin_<nome>` via `runzip.exe`
- `Resolve()` — `Source/Resource/Bitmap/TextureNames.cpp:33` redireciona **qualquer**
  textura para o prefixo da skin quando há skin ativa
- Paleta: `SkinPaletteColor()` — `Source/Resource/Bitmap/SkinPalette.cpp:8` (amostra
  `유저인터페이스\colorchip.bmp`)
- Aplicação: `CUIFrameWnd::SetSkinColors()` (`FrameSkin.cpp:82`),
  `RefreshSkinColors()` (`:51`), `Paint()` (`:68`),
  `UIWindowMgr::RefreshFrameSkins()` (`UIWindowMgr.cpp:1243`)

### Globais relevantes

| Global | Definição |
|---|---|
| `UIWindowMgr g_windowMgr` | `UIWindowMgr.cpp:297` |
| `CMiniPartyWndAreaMgr* g_miniPartyWndAreaMgr` | `UIWindowMgr.cpp:294` |
| `std::uint32_t g_windowUid` | `UIWindow.cpp:144` |
| `Singleton<CUIRegisterMgr>::s_instance` | `FrameSkin.cpp:17` |
| `g_uiInfoTempPath`, `g_uiInfoPath`, `g_uiInfoScriptPath` | `UIControl.cpp:47,50,53` |
| `CSnapMgr g_snapMgr`, `g_snapEnabled`, `g_snapDirection` | `SnapMgr.cpp:19,14,17` |
| `CooldownOwner* g_cooldownOwner` | `CooldownOwner.cpp:39` |
| `UIRequestJoinPartyMgr* g_requestJoinPartyMgr` | `UIRequestJoinPartyMgr.cpp:14` |
| `CSkinMgr g_skinInfo`, `g_defaultSkinPrefix` | `SkinMgr.cpp:8,11` |
| `g_skinDirectoryPrefix`, `g_skinArchivePrefix` | `SkinCatalog.cpp:10,12` |

### Snapping e geometria (`Source/UI/Layout/`)

`CSnapMgr` (`SnapMgr.h:9-30`) mantém o grafo de janelas conectadas; `SnapObject`
(`SnapObject.h:8`) é um vértice com 4 bordas; `SnapRectangle` (`SnapRectangle.h:7-24`)
faz o encaixe; `WindowGeometry` (`WindowGeometry.h:8-27`) guarda posição, tamanho,
surface, alpha e estado. A opção `TT_WINDOW_SNAP_ON_OFF` controla o comportamento
(`WindowSnapping.cpp:19`), e `g_snapMgr.Clear()` é chamado a cada troca de mapa
(`GameMode.cpp:7256`).

---

## 3. Fluxo login → jogo

1. **Startup** — `Source/Client/Application/Launcher.cpp:1231` chama `CUIRegisterMgr::Load()`
   (lê `savedata\UIInfo.lua` para posições/tamanhos salvos); `:1551-1552` ajusta o tamanho
   da tela e carrega `LoadUIRectInfo()`.
2. **Login** — `CLoginMode` (`Source/Client/Mode/LoginMode.cpp`) garante `WID_LOGINWND`
   (:3626), exige OTP quando aplicável (:1321, :1361, :1395, :1435), pede a segunda senha
   (:3754-3772) e abre `WID_SELECTSERVERWND` (:3643, :4061).
3. **Seleção/criação de personagem** — `WID_NEWSELECTCHARWND` (:3735),
   `WID_SECONDPASSWORDINPUTWND/EDITWND` (:3754-3772), com as variantes legadas
   `UIMakeCharWnd`/`UISelCharForUServerWnd`.
4. **Entrada no mundo** — `CGameMode::InitializeState()`
   (`Source/Client/Mode/GameMode.cpp:7240-7289`) cria a HUD, começando por
   `EnsureWindow(WID_BASICINFOWND)` (:7261), minimapa (:7256), chat (:7262), etc.
5. **Navegação pelas janelas** — a partir daí, `UIMenuIconWnd` (`Source/UI/Menu/`) é a
   barra de ícones que abre quase todas as janelas via `ToggleWindow`/`EnsureWindow`;
   janelas de sistema (receitas, convites, CAPTCHA) são abertas pelos handlers em
   `GameModePackets.cpp`, `GameModeNotices.cpp` e `GameModeHandlers.cpp`.

Todas as janelas com `WindowId` passam por `UIWindowMgr::EnsureWindow()`
(`Source/UI/Window/UIWindowMgr.cpp:4639`); janelas registradas por fábrica caem no
`default` (:7384-7395). O descarte é feito por `Shutdown()` (:930) e a persistência de
posição por `SaveUIRectInfo()`/`CUIRegisterMgr::SaveTemporary()`.

---

## 4. Login e criação de personagem

### `Source/UI/Login/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UILoginWnd` | `UILoginWnd.h`; `UILoginWnd.cpp`, `Source/UI/Dialogs/UIMessageBox.cpp`, `Source/UI/Window/UIFrameWnd.cpp` | Tela de login: fundo `bg_login.tga`, link "criar conta RAG", combo de contas salvas, campo de senha e botões Entrar/Sair. Controla `loginTypeCombo` e `loginExtra` ("G000"). | [J] |
| `UILoginOTPWnd` | `UILoginOTPWnd.h`; `UIMessageBox.cpp`, `UIFrameWnd.cpp` | Código OTP de autenticação em duas etapas: campo de texto e instruções. | [J] |
| `UISelectServerWnd` | `UISelectServerWnd.h`; `UIMessageBox.cpp`, `UIFrameWnd.cpp` | Lista de servidores com botões OK, Cancelar, Sair e Replay. | [J] |
| `UINewSelectCharWnd` | `UINewSelectCharWnd.h/.cpp` | Seleção de personagem: slots com nível, job e nome, botão deletar, balão de informações e preview 3D do personagem via `FuncDrawWNDChar`. | [J] |
| `UISelCharForUServerWnd` | `UISelCharForUServerWnd.h/.cpp`, `Source/UI/Shortcuts/ShortcutCooldowns.cpp` | Seleção de personagem para servidores dos EUA, com balão de informações no hover. | [J] |
| `UIMakeCharWnd` | `UIMakeCharWnd.h`; `UIMessageBox.cpp` | Criação antiga: escolha de sexo e controle de cabelo (`win_make2.bmp`). | [J] |
| `UINewMakeCharWnd` | `UINewMakeCharWnd.h/.cpp` | Criação nova: preview do personagem, estilos de cabelo, raça e parâmetros iniciais. | [J] |
| `UIChangeNameWnd` | `UIChangeNameWnd.h/.cpp` | Troca de nome do personagem: campo de edição, validação de limite e botões Confirmar/Cancelar. | [J] |
| `UIEmailAddressWnd` | `UIEmailAddressWnd.h`; `Source/UI/Acceptance/UIChooseSellBuyWnd.cpp` | Cadastro de e-mail da conta; confirmação envia `LMM_SET_EMAIL_ADDRESS`. | [J] |
| `UIPasswordWnd` | `UIPasswordWnd.h/.cpp`; `UIChooseSellBuyWnd.cpp` | Senha para entrar em salas de chat: campo e botões. | [J] |
| `UIItemDropCntWnd` | `UIPasswordWnd.h`; `Source/UI/Edit/UIEditCtrl.cpp` | Dialog genérico de quantidade de itens: campo numérico e botões. Base de `UIPasswordWnd`. | [J] |
| `UIStorePasswordInputWnd` | `UIPasswordWnd.h`; `UIChooseSellBuyWnd.cpp` | Base de entrada da segunda senha (senha de armazenamento). | [D] |
| `UISecondPasswordInputWnd` | `UIPasswordWnd.h`, `UIPasswordWnd.cpp`; `UIChooseSellBuyWnd.cpp` | Teclado numérico embaralhado da segunda senha, com contador e botões. | [J] |
| `UISecondPasswordEditWnd` | `UISecondPasswordEditWnd.h`; `UIChooseSellBuyWnd.cpp` | Variante de edição da segunda senha. | [J] |
| `UIWaitDBSaveWnd` | `UIWaitDBSaveWnd.h/.cpp` | Tela animada de espera enquanto os dados são gravados no banco. | [D] |
| `UIHairBitmap`, `UIHairStyleButton` | `UINewMakeCharWnd.h/.cpp` | Botões-imagem de cabelo com hover, clique duplo e troca de cursor. | [C] |
| `UIDescriptRace`, `UIDescriptRaceText` | `UIDescriptRace.h/.cpp` | Botão-imagem que alterna texto/imagem com a descrição da raça (humano/doram). | [C] |
| `FuncDrawWNDChar`, `FuncDrawOffset` | `FuncDrawWNDChar.h/.cpp` | Desenha o personagem em camadas nas telas de criar/selecionar. | [C] |
| `CharSlotInfo` | `UINewSelectCharWnd.h` | Dados de um slot de personagem (nome, nível, job). | [C] |

**Orquestração** (`Source/Client/Mode/LoginMode.cpp`): `WID_LOGINWND` (:3626),
`WID_SELECTSERVERWND` (:3643, :4061), `WID_NEWSELECTCHARWND` (:3735),
`WID_LOGINOTPWND` (:1321, :1361, :1395, :1435), `WID_SECONDPASSWORDINPUTWND`
(:3754, :3759), `WID_SECONDPASSWORDEDITWND` (:3765, :3772), `WID_MENUWND` (:2182),
`WID_NOTICECONFIRMWND` (:3987) e múltiplos `WID_WAITWND`.

---

## 5. Fila de entrada

### `Source/UI/EntryQueue/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIEntryQueueWnd` | `UIEntryQueueWnd.h/.cpp` | Fila de entrada (350×350): lista de filas, rótulos DP (vitória/empate/derrota), seleção e confirmação de inscrição. | [J] |
| `UIEntryQueueHelpWnd` | `UIEntryQueueWnd.h/.cpp` | Ajuda das filas: visualizador de texto e botão Fechar. | [J] |
| `UIEntryQueueRequestWnd` | `UIEntryQueueWnd.h/.cpp` | Confirmação/solicitação de entrada na fila. | [J] |
| `UIEntryQueueStandByWnd` | `UIEntryQueueWnd.h/.cpp` | Sala de espera: nome da fila, posição/ranking e quantidade de jogadores esperando. | [J] |
| `UIEntryQueueListBox` | `UIEntryQueueWnd.h/.cpp` | Lista interna de filas com seleção por clique. | [C] |

Criação central em `Source/UI/Window/UIWindowMgr.cpp:6484-6514`; aberturas em
`Source/Client/Mode/EntryQueueMgr.cpp:131,228,258`.
---

## 6. HUD e personagem

### `Source/UI/Status/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIBasicInfoWnd` | `UIBasicInfoWnd.h/.cpp` | HUD principal: nome, nível Base/Job, % de EXP, HP/SP/AP, Zeny e peso (versão recolhida mostra Lv/job/HP/SP compactos). Botões abrem Status, Opções, Inventário, Quest, Skill, Equip, Mapa, Amigos, guilda, chat e "fechar tudo". Criada por padrão no login (`WID_BASICINFOWND=0`). | [J] |
| `UIStatusWnd` | `UIStatusWnd.h`; `Source/UI/Acceptance/UIChooseSellBuyWnd.cpp` | Atributos (Força, Agilidade, Vitalidade, Inteligência, Destresa, Sorte) com bônus, além de peso, Zeny, ATK/DEF etc., em versão normal ou estendida. | [J] |
| `UIPetInfoWnd` | `UIPetInfoWnd.h`; `Source/UI/Dialogs/UIMessageBox.cpp`, `UIFrameWnd.cpp` | Informações do pet: nome, nível, fome/saciedade, amizade, ataque e defesa. Só existe se `g_session.petJob != -1`. | [J] |
| `UIHomunInfoWnd` | `UIHomunInfoWnd.h`; `UIMessageBox.cpp`, `UIFrameWnd.cpp` | Homúnculo: nome editável, nível, HP/SP e botões de carinho, alimentação e excluir. | [J] |
| `UIMerInfoWnd` | `UIMerInfoWnd.h`; `UIMessageBox.cpp` | Mercenário: nome, nível, tempo restante, amizade, contagem de chamados e abates. | [J] |
| `UIJobListWnd` | `UIJobListWnd.h/.cpp` | Agendamento de party: 6 caixas de seleção de classes e botão OK; envia `ID_CZ_PARTY_BOOKING_REQ_UPDATE`. | [J] |
| `UIPetEvolutionWnd` | `UIPetEvolutionWnd.h/.cpp` | Evolução de pet: ilustrações antes/depois, material (ovo), OK e Cancelar; envia `ID_CZ_PET_EVOLUTION`. | [J] |
| `UIPetTamingDeceiveWnd` | `UIPetTamingDeceiveWnd.h`; `UIChooseSellBuyWnd.cpp` | Animação de máquina (`slotmachine.act/.spr`) ao domar/caçar ovo de pet; fecha sozinha após o último frame. | [J] |
| `UIRebirthWnd` | `UIRebirthWnd.h/.cpp`, `Source/UI/Shortcuts/ShortcutCooldowns.cpp` | Menu de renascimento/reinício/saída com 5 botões (`MM_REBIRTH`, `MM_RESTART`, `MM_QUIT_GAME`). | [J] |

### `Source/UI/Skill/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UINewSkillListWnd` | `UINewSkillListWnd.h/.cpp`, `UINewSkillListWndHitTest.cpp` | Janela principal de habilidades: abas, pontos de skill, árvore/lista de habilidades e sprite do personagem. Permite subir nível (`IncreaseSkillLevel`), aplicar/cancelar pontos, arrastar para hotkey e abrir descrição. | [J] |
| `UISkillDescribeWnd` | `UISkillDescribeWnd.h`; `UIChooseSellBuyWnd.cpp`, `WindowOverlay.cpp` | Painel flutuante com nome e descrição da skill; botão de delay abre `WID_SKILLDELAYINFO` ao lado (`PlaceBeside`). | [J] |
| `UISkillListWnd` | `UISkillListWnd.h`; `Source/UI/Edit/UIEditCtrl.cpp` | Abas de habilidades do Homunculus e do Mercenário com barra de título em bitmap. | [J] |
| `UISkillNameChangeWnd` | `UISkillNameChangeWnd.h`; `UIChooseSellBuyWnd.cpp` | Campo para renomear uma habilidade. | [J] |
| `UIGraffiStrboxWnd` | `UIGraffiStrboxWnd.h/.cpp` | Editor de texto do grafite no chão (máx. 20 caracteres), com OK/Cancelar. | [J] |
| `UIDebuffRemoveWnd` | `UIDebuffRemoveWnd.h/.cpp` | Pequeno botão centralizado (180×47) para remover o debuff ativo (`EFST_BLOCK`); implementação também em `Source/UI/Chat/UIZeroChatWnd.cpp`. | [J] |

### `Source/UI/Gauges/` — controles de barra

Todos derivam de `UIWindow` e são desenhados dentro de outras janelas (sem WID próprio).

| Controle | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIBarGraph`, `UIBarGraph2`, `UIBarGraph3`, `UIBarGraph4` | `UIBarGraph.h/.cpp`, `UIPetInfoBarGraph.cpp` | Barras percentuais genéricas com sprite e cores configuráveis; ficam vermelhas abaixo de 25%. `UIBarGraph3` é a base com ponteiros valor/máximo. | [C] |
| `UIINT64BarGraph` | `UIBarGraph.h`, `UIPetInfoBarGraph.cpp` | Barra com valores `std::int64_t` (current/maximum) e cor de fundo configurável. | [C] |
| `UIPetInfoBarGraph` | `UIBarGraph.h`, `UIPetInfoBarGraph.cpp` | Barra azul de porcentagem para fome/amizade do pet. | [C] |
| `UIBarGraphHomun` | `UIBarGraph.h/.cpp` | Barra do Homunculus em 3 partes, com texto "atual / máximo" (64 bits), vermelha abaixo de 25%. | [C] |
| `UIBarGraphPlayer` | `UIBarGraph.h/.cpp` | Barra de HP/SP do jogador com fundo `gze_bg1.bmp` e texto "atual / máximo". | [C] |
| `UIBarGraphPlayerAP` | `UIBarGraph.h/.cpp` | Igual à anterior, para AP; fica vermelha quando cheia. | [C] |
| `UIGage`, `UIPcGage`, `UIRechargeGage`, `UIPlayerGage`, `UIMonsterGage` | `UIPcGage.h`, `UIPlayerGage.cpp` | Base com paleta de 8 cores; medidor de HP/SP do jogador, medidor de recarga (0/100), barra de 1 a 3 barras conforme o tipo de criatura (jogador, homúnculo, mercenário, pet) e barra de HP de monstro com limite por cor. | [C] |

### `Source/UI/Shortcuts/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIShortCutWnd` | `UIShortCutWnd.h/.cpp`, `ShortcutControls.cpp`, `ShortcutPainting.cpp`, `ShortcutGrid.cpp`, `ShortcutActivation.cpp`, `ShortcutBindings.cpp`, `ShortcutDetails.cpp`, `ShortcutDrop.cpp`, `ShortcutPress.cpp`, `ShortcutTooltip.cpp`, `ShortcutVisibility.cpp`, `NormalItemSlotLoad.cpp` | Grade configurável de atalhos (F12): linhas/colunas com botões +/-, checkbox de banco, ícones de itens/skills, nomes, recarga e aba de guia de hotkeys. Itens e skills são arrastados e associados a teclas. | [J] |
| `UIQuickSlotWnd` | `UIQuickSlotWnd.h/.cpp`, `ShortcutCooldowns.cpp` | Barra rápida de 2 slots desenhada de `quickslot.bmp`: realce de seleção, ícones de item/skill e contadores de tempo `%02d:%02d:%02d`. Criada por script Lua (`UIWindowFactory.cpp`). | [J] |
| `ShortcutGrid`, `ShortcutCooldownIcon`, `ShortcutCooldownRecord` | `ShortcutGrid.h/.cpp`, `ShortcutCooldowns.h/.cpp` | Grade de slots e registro/ícone de recarga dos atalhos. | [C] |

### `Source/UI/Cooldowns/`, `Source/UI/SkillDelayInfo/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `CUISkillDelayInfo` | `SkillDelayInfo.h`, `UISkillDelayInfo.cpp` | Tabela de tempos de recarga por nível de uma skill (colunas e rótulos MSI 4254–4305), descrição e avisos. Aberta pelo botão de delay da `UISkillDescribeWnd`. | [J] |
| `CUIDelayItem`, `CUITime`, `CDelayItemData` | `SkillDelayInfo.h` | Linha da lista, célula de tempo e dados por nível. | [C] |
| `CooldownOwner`, `CooldownState`, `CooldownDrawing`, `CooldownEdge` | `CooldownOwner.h/.cpp`, `CooldownState.h/.cpp`, `CooldownDrawing.h/.cpp` | Infraestrutura de recarga: mapa global `g_cooldownOwner`, estado (duração, início, ângulo, 24 vértices) e geração dos comandos de renderização DX9 para os ajustes de recarga. Não criam janelas. | [C] |

### `Source/UI/Emotion/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIEmotionWnd` | `UIEmotionWnd.h/.cpp` | 10 linhas editáveis para associar emoções/textos a Alt+1…Alt+0 (`g_session.m_emotionHotkeys`), botão "view" que abre a lista de emoções Cash e botão de fechar "Alt+M". | [J] |

---

## 7. Itens, equipamento, runas e comércio

> Muitas janelas clássicas desta área têm o `.h` na própria pasta, mas a implementação em
> `Source/UI/Edit/UIEditCtrl.cpp`, `Source/UI/Acceptance/UIChooseSellBuyWnd.cpp`,
> `Source/UI/Window/UIFrameWnd.cpp` ou `Source/UI/Dialogs/UIMessageBox.cpp`.

### `Source/UI/Items/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIItemWnd` | `UIItemWnd.h`; `Edit/UIEditCtrl.cpp` | Inventário principal do jogador: grade de itens com ícones, nomes, quantidades e tooltips. | [J] |
| `UIEquipWnd` | `UIEquipWnd.h`; `Acceptance/UIChooseSellBuyWnd.cpp` | Equipamento do personagem: slots, abas, destaque e modo de troca (`swapModeCheck`); também abre para ver o equipamento de outros jogadores. | [J] |
| `UISwapEquipmentWnd` | `UISwapEquipmentWnd.h/.cpp` | Troca rápida de equipamentos (modo swap do `UIEquipWnd`), bloqueada durante uma troca com outro jogador. | [J] |
| `CUIEquipmentPropertiesWnd` | `UIEquipmentPropertiesWnd.h/.cpp` | Painel moderno de propriedades de equipamento: lista de atributos rótulo/valor em abas (fábrica CUI 10001). | [J] |
| `UIPreviewEquipWnd` | `UIPreviewEquipWnd.h/.cpp` | Prévia do equipamento no personagem 3D, com rotação e locais de headgear. | [J] |
| `UISecondCostumeWnd` | `UISecondCostumeWnd.h/.cpp` | Segundo costume: combos por categoria, lista e prévia do personagem. | [J] |
| `CMergeItemWnd` | `MergeItemWnd.h/.cpp` | Fusão de itens iguais: grade de seleção e `RequestMerge()`. | [J] |
| `UIChangeMaterialWnd` | `UIChangeMaterialWnd.h/.cpp` | Troca de materiais: entradas, resultados e quantidades. | [J] |
| `UIGradeEnchantWnd` | `UIGradeEnchantWnd.h/.cpp` | Encantamento por grau: materiais, taxa, bônus por passo e botões iniciar/ajustar realce. | [J] |
| `UIRefiningWnd` | `UIRefiningWnd.h/.cpp` | Refinamento: materiais, custo e estados de sucesso/falha/downgrade, com botões refinar/voltar/repetir e aviso. | [J] |
| `UIWeaponRefineWnd` | `UIWeaponRefineWnd.h/.cpp` | Lista/janela de refino de armas por item. | [J] |
| `UIItemReformWnd` | `UIItemReformWnd.h/.cpp` | Reforma/redefinição de itens: lista e painel de detalhes. | [J] |
| `UIItemRepairWnd` | `UIItemRepairWnd.h/.cpp` | Conserto de itens: lista de entradas (índice, ID e dados do item). | [J] |
| `UIItemIdentifyWnd` | `UIItemIdentifyWnd.h`; `UIChooseSellBuyWnd.cpp` | Identificação de itens: lista rolável e título; base das listas `UIMakingArrowListWnd` (setas de fabricação) e `UIPetEggListWnd` (ovos de pet). | [J] |
| `UIItemCompositionWnd` | `UIItemIdentifyWnd.h`; `UIChooseSellBuyWnd.cpp` | Composição de itens. | [J] |
| `UIItemStoreWnd` | `UIItemStoreWnd.h/.cpp` | Armazém/loja de itens do jogador: abas, busca, arrastar e soltar. | [J] |
| `UIItemPurchaseWnd` | `UIItemPurchaseWnd.h`; `Edit/UIEditCtrl.cpp` | Compra de itens da loja: campo de quantidade e título. | [J] |
| `UIItemSellWnd`, `UIItemSellWnd2` | `UIItemSellWnd.h`, `UIItemSellWnd2.h`; `Edit/UIEditCtrl.cpp` | Venda de itens da loja; a variante 2 usa `shopId`. | [J] |
| `UIItemShopWnd`, `UIItemShopWnd2` | `UIItemShopWnd.h`, `UIItemShopWnd2.h`; `Edit/UIEditCtrl.cpp` | Janelas da loja (modos venda/compra, `sellMode`, `interactionDisabled`). | [J] |
| `UIParaItemPurchaseWnd`, `UIParaItemShopWnd`, `UIParaResultWnd` | `UIParaItemShopWnd.h/.cpp` | Variantes "para" (presente/parcelado) de compra, loja e resultado. | [J] |
| `UILapineBoxWnd`, `UILapineUpgradeBoxWnd` | `UILapineScrollBar.h`, `UILapineUpgradeBoxWnd.h`, `UILapineBoxWnd.cpp` | Caixa de Lapine (upgrade e não-upgrade) com lista de ingredientes e faixas `minRefine`/`maxRefine`. | [J] |
| `CUICollectionSystemWnd` | `UICollectionSystemWnd.h/.cpp` | Sistema de coleções: animação (`CActRes`/`CSprRes`) do item/coleção selecionado. | [J] |
| `UIItemCollectionWnd`, `UICombinedCardItemCollectionWnd` | `UIItemCollectionWnd.h`; `UIChooseSellBuyWnd.cpp` | Coleção de itens e de cartões combinados: ficha técnica, visualizador de texto e botões de movimento. | [J] |
| `UIItemCollection_ComparisonWnd`, `UICombinedCardItemCollection_ComparisonWnd` | `UIItemCollectionWnd.h`; `UIChooseSellBuyWnd.cpp` | Comparação lado a lado de itens/cartões. | [J] |
| `UIMerchantItemLogWnd` | `UIMerchantItemLogWnd.h/.cpp` | Log de vendas do mercador: nome, item, horário e ID do personagem. | [J] |
| `UISelectCartWnd` | `UISelectCartWnd.h`; `UIChooseSellBuyWnd.cpp` | Seleção de carrinho (`cartTypes`). | [J] |
| `UIExchangeWnd` | `UIExchangeWnd.h`; `UIChooseSellBuyWnd.cpp` | Troca de itens legada: listas própria/parceira, zeny e confirmação local/remota; ainda bloqueia ações enquanto `WID_EXCHANGEUI` existe. | [J] |
| `UIItemBaseWnd` | `UIItemBaseWnd.h`; `Edit/UIEditCtrl.cpp` | Classe base das janelas de grade de itens (rolagem, `GetItemAt`, `StoreInfo`). | [C] |
| `CUIGameItem`, `CUIGameItemWithNum` | `UIGameItem.h/.cpp` | Controle gráfico de item (ícone, nome, quantidade, tooltip e callback de clique), reutilizado em várias janelas. | [C] |
| `UICardItemIllustWnd` | `UICardItemIllustWnd.h`; `UIChooseSellBuyWnd.cpp` | Ilustração ampliada de item-cartão: bitmap, nome e estado de identificação. | [C] |
| `UIIllustWnd`, `UIMultiIllustWnd` | `UIIllustWnd.h/.cpp` | Visualizadores de ilustração simples e múltipla de imagens de itens/cards. | [C] |
| `UIIngredientInfoWnd` | `UIIngredientInfoWnd.h`, `UILapineBoxWnd.cpp`, `UILapineScrollBar.cpp` | Tooltip de ingrediente (item, quantidade, insuficiência) usado na caixa de Lapine. | [C] |
| `UIItemMoveInfo` | `UIItemMoveInfo.h/.cpp` | Botão com dados de `ITEM_INFO` para mover item entre coleções. | [C] |
| `UIItemParamChangeDisplayWnd` | `UIItemParamChangeDisplayWnd.h/.cpp` | Variação de atributos de um item (antes/depois, equipado vs. item). | [C] |
| `UIItemStoreFindWnd`, `UIItemStoreSubWnd` | `UIItemStoreFindWnd.h`, `UIItemStoreSubWnd.h`; `Edit/UIEditCtrl.cpp` | Busca/filtro e aba secundária do armazém (`FilterByName`, `Sort2`). | [C] |
| `UIItemStoreComboBox`, `UIItemStoreComboBoxWnd` | `UIItemStoreComboBox.h/.cpp` | Combo box customizado e sua janela suspensa. | [C] |
| `UINotifyItemObtainWnd` | `UINotifyItemObtainWnd.h`; `UIChooseSellBuyWnd.cpp` | Notificação temporária (com timeout) de item obtido: ID, mensagem e `ITEM_INFO`. | [C] |
| `UIMakeTargetListWnd`, `UIMakeTargetProcessWnd`, `UIMakeTargetResultWnd` | `UIMakeTargetListWnd.h/.cpp`, `UIMakeTargetProcessWnd.h/.cpp`, `UIItemRepairWnd.cpp` | Lista de alvos de fabricação, processo com até 3 materiais e painel de sucesso/falha. | [C] |
| `UIMerchantItemLogWnd::lcData`, `UISpellListWnd`, `UIMakeArrowListWnd`, `UIPetEggListWnd`, `UISwapBitmapButton`, `UIRefining_*`, `UIGradeEnchant_Btn*` | headers da pasta | Listas de magias, botões e controles internos dos fluxos de item. | [C] |

### `Source/UI/Shop/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIBank_NewWnd` | `UIBank_NewWnd.h`; `Window/UIFrameWnd.cpp`, `Dialogs/UIMessageBox.cpp` | Banco (armazenamento de itens e zeny), versão nova. | [J] |
| `UIBartermarketWnd`, `UIExpandedBartermarketWnd` | `UIBartermarketWnd.h/.cpp` | Mercado de troca (barter) de itens e sua versão expandida. | [J] |
| `UIBarterItemPurchaseWnd`, `UIExpandedBarterItemPurchaseWnd` | `UIBartermarketWnd.h/.cpp` | Compra de itens no mercado de troca, versão normal e expandida. | [J] |
| `UIMerchantItemWnd` | `UIMerchantItemWnd.h`; `Edit/UIEditCtrl.cpp` | Janela principal de negociação com mercador. | [J] |
| `UIMerchantItemShopWnd`, `UIMerchantItemMyShopWnd` | `UIMerchantItemShopWnd.h`, `UIMerchantItemMyShopWnd.h`; `Edit/UIEditCtrl.cpp` | Itens à venda na loja do mercador e itens da própria loja. | [J] |
| `UIMerchantItemPurchaseWnd`, `UIMerchantItemPurchaseMSGWnd` | `UIMerchantItemPurchaseWnd.h`, `UIMerchantItemPurchaseMSGWnd.h`; `Edit/UIEditCtrl.cpp` | Compra de item na loja de outro jogador e mensagem de confirmação. | [J] |
| `UIMerchantMirrorItemWnd` | `UIMerchantMirrorItemWnd.h`; `Edit/UIEditCtrl.cpp` | Janela "espelho" de itens do mercador. | [J] |
| `UIMerchantShopMakeWnd` | `UIMerchantShopMakeWnd.h`; `Edit/UIEditCtrl.cpp` | Criação/configuração da loja do mercador: título, itens e suspensão. | [J] |
| `UInCashWnd`, `UInCash_CallWnd` | `UInCash_CallWnd.h`; `UIChooseSellBuyWnd.cpp` | Janela nCash com itens/quantidades e auxiliar de abertura. | [J] |
| `UISerachStoreInfoWnd` | `UISerachStoreInfoWnd.h/.cpp` | Busca de informações de loja: campo de edição, rádios e botões. | [C] |
| `UIMerchantShopTitle` | `UIMerchantShopTitle.h/.cpp` | Rótulo flutuante sobre o mercador com o título da loja. | [C] |
| `UINoticeMessageBox_LockSellItem` | `UINoticeMessageBox_LockSellItem.h`; `Edit/UIEditCtrl.cpp` | Aviso de que a venda do item está bloqueada. | [C] |
| `UIPurchaseButton`, `UIExpandedBarterPurchaseButton`, `PriceColors`, `PriceColor()`, `PriceCommission()` | `UIBartermarketWnd.cpp`, `PriceColor.h/.cpp`, `PriceCommission.h/.cpp` | Botões de compra e auxiliares de cor de preço e cálculo de comissão. | [C] |

### `Source/UI/Exchange/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `CUIExchangeUI` | `UIExchangeUI.h/.cpp` | Troca moderna de itens entre jogadores (fábrica CUI 10011): slots próprios e do parceiro, zeny e aceite. | [J] |
| `CUIItem`, `CItemData` (Exchange) | `UIExchangeUI.h/.cpp` | Linha da lista de itens trocados e dado interno. | [C] |

### `Source/UI/CashShop/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UICashShopWnd` | `UICashShopWnd.h/.cpp` | Loja de cash: banners, catálogo e carrinho de itens. | [J] |
| `UICashShopWnd_Cart` | `UICashShopWnd.h/.cpp` | Painel do carrinho da loja de cash. | [J] |
| `UIMileageWnd` | `UIMileageWnd.h/.cpp` | Milhagem: saldo e itens resgatáveis com pontos. | [J] |
| `UICashShopWnd_Banner`, `UICashShopWnd_Item`, `UICashShopWnd_CartItem` | `UICashShopWnd.h/.cpp` | Banner promocional, item do catálogo e linha do carrinho. | [C] |
| `UIPayConfirmWnd` | `UIPayConfirmWnd.h`; `Dialogs/UIMessageBox.cpp` | Confirmação de pagamento (deriva de `UIMessageBox`). | [C] |

### `Source/UI/CashEmotion/`

Os headers ficam em `Source/UI/CashEmotion/`; a implementação está em `Source/Contents/CashEmotion/CashEmotionMgr.cpp`.

| Classe | O que exibe / faz | Tipo |
|---|---|---|
| `UICashEmotionListWnd` | Lista de emoções cash com abas (básicas, compradas, não compradas, busca): listas roláveis, campo de busca, botões Voltar/Buscar/Mini-UI/Comprar e texto de validade (`WID_CASHEMOTIONLISTWND=87`). | [J] |
| `UICashEmotionMiniWnd` | Mini-janela de sugestões de emoções acima do campo de chat: até 3 emoções por página com botões anterior/próximo. Criada diretamente em `UIShortCutWnd.cpp:1539-1548`. | [J] |
| `UICashEmotionListChildWnd_Abstract/_Basic/_Purchase/_Search/_UnPurchased` | Filhas da lista: abas básica, compra, busca e não compradas. | [C] |
| `UICashEmotionPack` e variantes `_Purchase/_Search/_Search_Normal/_Search_UnPurchased/_Unpurchase` | Cartão visual do pacote: fundo, título, peças, preço, selo de promoção e textos de validade. | [C] |
| `UICashEmotionPiece`, `UICashEmotionSprBtn` | Peça/emote individual (sprite, quadro de animação, estado travado, tooltip e hover) e botão sprite usado pelas peças. | [C] |
| `UICashEmotionScrollBar`, `UICashEmotionScrollWnd` | Barra de rolagem com estado desabilitado e base rolável das listas. | [C] |
| `ICashEmotionAction`, `CCashEmotionAction_Play/_Register/_SelectedUnPurchasedPack` | Ações internas: tocar, registrar e selecionar pacote. | [C] |

Abertura: `EnsureWindow(WID_CASHEMOTIONLISTWND)` em `UIEmotionWnd.cpp:128-133`,
`UIWindowMgr.cpp:4329-4332` (atalho) e `CashEmotionMgr.cpp:450-458` (pacote não comprado);
fábrica em `UIWindowMgr.cpp:6085-6098`.

### `Source/UI/SelectPackageItemBox/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `CUISelectPackageItemBox` | `SelectPackageItemBox.h`, `UISelectPackageItemBox.cpp` | Escolha de qual item de um pacote receber (fábrica CUI 10033): abas, lista de itens e informações. | [J] |
| `CUIItemInfo`, `CUITabInfo`, `CTabInfoData` | idem | Linha de item, aba e dado interno da seleção. | [C] |
| `UIPackageBoxNameList` | `UIPackageBoxNameList.h/.cpp` | Lista legada de nomes de caixas/pacotes. | [C] |

### `Source/UI/StylingShop/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIStylingShopWnd` | `UIStylingShopWnd.h/.cpp` | Loja de estilização (`WID_STYLINGSHOPWND=281`): prévia do personagem, abas de estilização, botão Comprar, saldo de Zeny e botão fechar. A compra aplica o estilo via pacote `0xBF7`. | [J] |
| `UIMyStyleWnd` | `UIStylingShopWnd.h/.cpp` | Aba "meu estilo": 2 slots de combinações salvas, botões excluir/girar e `LoadLikeList`/`SaveLikeList`. | [J] |
| `UICostumeChangeWnd`, `UIAccessoryCusWnd`, `UIBasicStylingWnd` | `UIStylingShopWnd.h/.cpp` | Abas de troca de traje (grupos de job 2/3), acessórios e estilização básica (paleta e botão padrão). | [J] |
| `UI2ndCostumeWnd` | `UIStylingShopWnd.h/.cpp` | Layout de segundo traje com checkboxes ocultar/mostrar; tratado em `SendMsg` sob `STYLINGSHOP_LAYOUT_2ND_COSTUME`, mas não é adicionado como aba no `OnCreate` atual. | [J] |
| `UIDisplayCharacter` | `UIStylingShopWnd.h/.cpp` | Prévia animada do personagem: carrega e copia estilo, troca cabeça/body/paleta/acessórios, direção e botões de favorito/rotação/refresh. | [C] |
| `UIShowInfoWnd` | `UIStylingShopWnd.h/.cpp` | Painel de pagamento/confirmação: até 8 checkboxes, ícones de Zeny/itens, validação e envio da mudança de estilo. | [C] |
| `UIStylingshopTabParentWnd` | `UIStylingShopWnd.h/.cpp` | Classe base das abas (guarda `m_display` e `m_showInfo`). | [C] |
| `UISlotOfMyStyleWnd`, `UISlotForSelectWnd`, `UIAccessoryShowCase`, `UI2ndCostumeCheckBox`, `UIStylingShopButton`, `UIAccBitmapButton` | `UIStylingShopWnd.h/.cpp` | Slot de estilo salvo, slot clicável, vitrine rolável de acessórios, checkbox e botões customizados. | [C] |

Abertura: `EnsureWindow(WID_STYLINGSHOPWND)` em `GameModeNotices.cpp:1899-1917`
(`OpenServiceWindow`, tipo 1); fábrica em `UIWindowMgr.cpp:6901-6910`.

### `Source/UI/Rodex/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIOpenMailBoxWnd` | `UIOpenMailBoxWnd.h/.cpp` | Ponto de entrada do correio; abre a caixa de entrada. | [J] |
| `UIRodexInboxWnd` | `UIRodexInboxWnd.h/.cpp` | Caixa de entrada: lista de cartas, remetente e itens anexos. | [J] |
| `UIRodexContentsWnd` | `UIRodexContentsWnd.h/.cpp` | Leitura da carta: texto, zeny e itens recebidos. | [J] |
| `UIRodexComposeWnd` | `UIRodexComposeWnd.h/.cpp` | Redação/envio de carta com anexo de item e zeny. | [J] |
| `UIRodexScrollBar`, `UIRodexEditCtrl3` | `UIRodexComposeWnd.h/.cpp` | Barra de rolagem e controle de edição customizados da redação. | [C] |

### `Source/UI/RuneSystem/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIRuneSystemWnd` | `UIRuneSystemWnd.h` (e `UIRuneSystemWindows.h`), `UIRuneSystemWnd.cpp` | Sistema de runas: abas, lista de conjuntos/runas, tags, painel de conjunto, de runa individual e de decomposição; envia pacote `0x0BE0` ao abrir. | [J] |
| `UIRuneSystem_DecomResultWnd` | `UIRuneSystemWnd.h`, `UIRuneSystemWnd.cpp` | Resultado da decomposição de runas/itens: até 8 itens com quantidades e total. | [J] |
| `UIRuneSystemTab`, `UIEquipRuneSetWnd`, `UIRuneSystem_tagListWnd` | `UIRuneSystemWnd.h/.cpp` | Barra de 4 abas, painel do conjunto equipado e lista de tags. | [C] |
| `UIRuneSet_Info`, `UIRune_Info`, `UIRune_Decom`, `UIRune_ViewInfo` | `UIRuneSystemWnd.h/.cpp` | Detalhes do conjunto (ativar/equipar, grau, medidor, descrição e 7 recompensas), detalhes da runa e painel de decomposição com radio buttons e item selecionado. | [C] |
| `UIRuneSystem_ActiveWnd`, `UIRuneSystem_DecomItemWnd` | `UIRuneSystemWnd.h/.cpp` | Grade de itens/runas ativos com contadores, hit test e clique direito; variante de decomposição. | [C] |
| `UIGage_Circle` | `UIRuneSystemWnd.h/.cpp` | Medidor circular com estados vazio/cheio/máximo. | [C] |
| `UIRuneSetList`, `UIRuneList`, `UIDecomlist`, `UIRuneSetinfoList`, `UIRuneSetReWard`, `UIRuneSystem_Decom_RadioBtn` | `UIRuneSystemWnd.h/.cpp` | Listas roláveis de conjuntos, runas e decomposição, linhas descritivas, botões de recompensa e radio button com bitmap desabilitado. | [C] |
| `RuneSetInfoLine`, `RuneSystemOpenPacket`, `RuneSetEquipPacket`, `RuneDecomRequestPacket`, `RuneDecomResultPacket` | `UIRuneSystemWnd.h` | Estruturas de dados e pacotes do sistema. | [C] |

Abertura por `EnsureWindow(WID_RUNESYSTEMWND=361)` em `GameModeHandlers.cpp:2631-2639`
(`ToggleWindow169`), por pacote `0x0BE0` (`GameModePackets.cpp:27957-27965`) e pela fábrica
em `UIWindowMgr.cpp:7342-7362`; o resultado da decomposição é aberto em
`GameModeHandlers.cpp:1981-1992`. Fechar a janela principal também fecha
`WID_RUNESYSTEM_DECOMRESULTWND=362` (`UIWindowMgr.cpp:2765-2770`).

> As janelas CUI `CUIEnchantUI` (10006), `CUIProbabilityTable` (10012) e
> `CUIEquipmentPropertiesWnd` (10001) usam o mesmo padrão de registro descrito na
> [arquitetura](#2-arquitetura-da-interface); as duas primeiras estão detalhadas na
> [seção 10](#10-configurações-eventos-e-sistemas).

---

## 8. Social: party, guilda, clã e chat

### `Source/UI/Party/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIMiniPartyWnd` | `UIMiniPartyWnd.h/.cpp` | Painel arrastável por membro do grupo: ícone de classe, coroa de líder, nível, nome, mapa, estado morto/offline e medidor HP/SP, com menu de contexto (convidar, sussurrar, expulsar). Gerenciado por `CMiniPartyWndAreaMgr`, não por WID. | [J] |
| `UIMiniPartyInfoWnd` | `UIMiniPartyWnd.h/.cpp`, `Source/Contents/Messenger/MessengerMember.cpp` | Conteúdo de cada mini-janela: ícone de job, coroa, nível, nome, mapa e barras de HP/SP. | [C] |
| `UISeekPartyWnd` | `UISeekPartyWnd.h/.cpp` | Barra do pedido de grupo ativo: faixa de nível, botões minimizar/fechar/rewrite/cancelar, animação e tempo decorrido. | [J] |
| `UISeekPartyMBWnd` | `UISeekPartyMBWnd.h/.cpp` | Cadastro de procura de grupo: classes (até 6), nível, tipo/categoria de mapa e botões OK/Cancelar/Minimizar. | [J] |
| `UISeekPartyListWnd` | `UISeekPartyListWnd.h/.cpp` | Resultados da busca de grupos: filtros de mapa/nível/classe, anúncios roláveis e botões para criar, ajuda e ingressar. | [J] |
| `UIRequestJoinPartyWnd` | `UIRequestJoinPartyWnd.h/.cpp` | Pedido de entrada no grupo: ícone de classe e nível do candidato, nome e mensagem, Aceitar/Recusar e opção bloquear. | [J] |
| `UIPartySettingWnd` | `UIPartySettingWnd.h`; `Source/UI/Acceptance/UIChooseSellBuyWnd.cpp` | Configuração do grupo: divisão de EXP, coleta/distribuição de itens e criação de grupo com nome. | [J] |
| `UIPartyInvitationToWnd` | `UIPartySettingWnd.h`; `UIChooseSellBuyWnd.cpp` | Convite por nome de jogador: campo de texto e botões OK/Cancelar. | [J] |
| `UIRegisterPartyWnd` | `UIRegisterPartyWnd.h/.cpp` | Anúncio do grupo no quadro da agência: título, slots de classe (`UIJobSlotButton`), nível mínimo e confirmação. | [J] |
| `UIApplyForPartyWnd` | `UIApplyForPartyWnd.h/.cpp` | Candidatura a um grupo anunciado: dados do grupo e campo de mensagem. | [J] |
| `UIAdvenPartyBoardWnd` | `UIAdvenPartyBoardWnd.h/.cpp` | Quadro da agência de aventureiros: abas (meu grupo, cadastro, busca), lista de grupos, filtros e botões criar/inscrever/candidatar/detalhes/atualizar. | [J] |
| `UIPartyInfoWnd` | `UIPartyInfoWnd.h/.cpp` | Item de anúncio na lista: título, nível e contagens tanque/dealer/healer/assist. | [C] |
| `UIPartyBookingHelpWnd` | `UIPartyBookingHelpWnd.h/.cpp` | Ajuda sobre o sistema de agendamento/busca de grupos. | [J] |
| `UIJobSlotButton` | `UIJobSlotButton.h/.cpp` | Botão com ícone de classe para filtros e slots de formulários. | [C] |
| `UIRequestJoinPartyMgr` | `UIRequestJoinPartyMgr.h/.cpp` | Fila de pedidos de entrada e controle de exibição/bloqueio da janela. | [C] |
| `CMiniPartyWndAreaMgr`, `CMiniPartyWndSortArea`, `MiniPartyGridPoint`, `MiniPartyGridRectangle` | `MiniPartyWndAreaMgr.h`, `MiniPartyPlacement.h`, `MiniPartyGrid.h` | Grade de células que posiciona e ordena as mini-janelas do grupo na tela. | [C] |

### `Source/UI/Guild/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIGuildInfoManageWnd` | `UIGuildWnd.h/.cpp` | Aba Informações: nome, nível, mestre, total/online, nível médio, terra, EXP, brasão, guildas aliadas/hostis e lista de Agit; editar/dissolver. | [J] |
| `UIGuildMemberManageWnd` | `UIGuildWnd.h/.cpp` | Aba Membros: lista ordenável (nome, cargo, nível), filtro somente online e菜单 promover/expulsar/sussurrar. | [J] |
| `UIGuildPositionManageWnd` | `UIGuildWnd.h/.cpp` | Aba Cargos: 11 cargos com nome, imposto e permissões convidar/expulsar/armazenar. | [J] |
| `UIGuildSkillWnd` | `UIGuildWnd.h/.cpp` | Aba Habilidades: ícone, nível, custo de SP ou passiva, pontos de habilidade e botão subir nível (mestre). | [J] |
| `UIGuildBanishedMemberWnd` | `UIGuildWnd.h/.cpp` | Aba Expulsos: lista de nomes banidos e motivo. | [J] |
| `UIGuildNoticeWnd` | `UIGuildWnd.h/.cpp` | Aba Aviso: título e corpo (até 119 caracteres, com contador) e envio do aviso. | [J] |
| `UIGuildTotalInfoWnd` | `UIGuildWnd.h/.cpp` | Aba Informações gerais: 12 linhas roláveis com estatísticas agregadas. | [J] |
| `UIGuild_Storage_Log` | `UIGuild_Storage_Log.h/.cpp`, `Source/UI/Chat/UIZeroChatWnd.cpp` | Registro do baú da guilda: data, jogador, item e quantidade (10 linhas), abas e botões fixar/desafixar/fechar. | [J] |
| `UIEmblemWnd` | `UIEmblemWnd.h/.cpp` | Brasão da guilda sobre o personagem no mundo, com moldura opcional em modo de cerco. | [J] |
| `UIAgitMessageBox` | `UIAgitWnd.h/.cpp` | Confirmação de Agit: nome, custo em Zeny e pontos da guilda. | [J] |
| `UIGuildHelperWnd` | `UIGuildHelperWnd.h/.cpp` | Ajuda para quem não tem guilda: aviso e botões Ajuda, Criar Guilda e OK. | [J] |
| `UICreateGuildWnd` | `UIGuildHelperWnd.h/.cpp` | Nome da guilda com OK/Cancelar; modos criar e dissolver. | [J] |
| `UIGuildTipWnd` | `UIGuildHelperWnd.h/.cpp` | Dicas da guilda em visualizador de texto. | [J] |
| `UIGuildLeaveReasonDescWnd` | `UIGuildHelperWnd.h/.cpp` | Motivo de sair da guilda (até 39 caracteres). | [J] |
| `UIGuildBanReasonDescWnd` | `UIGuildHelperWnd.h/.cpp` | Motivo da expulsão de um membro. | [J] |
| `UIGuildWnd`, `UIListBoxAgit`, `UIListBoxAgitMenu` | `UIGuildWnd.h/.cpp`, `UIAgitWnd.h/.cpp` | Base abstrata das abas e listas de Agit com clique/hover e ações com custo. | [C] |

### `Source/UI/Clan/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIClanInfoManageWnd` | `UIClanWnd.h/.cpp` | Informações do clã: brasão, nome, clãs aliados, mestre, URL/map, membros online, ilustração e listas de clãs aliados/hostis. | [J] |
| `UIClanWnd` | `UIClanWnd.h/.cpp` | Base abstrata da janela de clã (barra de título, faixa de aba e fundo). | [C] |

### `Source/UI/Chat/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UINewChatWnd` | `UINewChatWnd.h/.cpp`, `ChatSuggestions.cpp` | Chat principal: abas de histórico, campo de sussurro, campo de mensagem com tags de item/navegação, seletor de canal (todos/grupo/guilda/clã), sugestões de entrada e botões de redimensionar/fixar/adicionar aba. | [J] |
| `UIWhisperWnd` | `UIWhisperWnd.h/.cpp` | Conversa privada individual com um alvo: histórico, campo de entrada e redimensionador. Criada sob demanda. | [J] |
| `UISubChatHisWnd` | `UISubChatHisWnd.h/.cpp`, `ChatSuggestions.cpp` | Aba de chat destacada da janela principal: título, histórico, campo de entrada, botões fixar/opções/minimizar e redimensionador; pode ser reanexada. | [J] |
| `UIChatRoomWnd` | `UIChatRoomWnd.h`; `Source/UI/Window/UIFrameWnd.cpp`, `Source/UI/Dialogs/UIMessageBox.cpp` | Sala de bate-papo: histórico, lista de membros, campo de mensagem, botão sair (`/q`), redimensionador e salvamento do log. | [J] |
| `UIChatRoomMakeWnd` | `UIChatRoomMakeWnd.h/.cpp` | Criação de sala: nome, senha, tipo e limite de membros. | [J] |
| `UIChatRoomChangeWnd` | `UIChatRoomMakeWnd.h/.cpp` | Alteração das configurações de uma sala existente. | [J] |
| `UIChatRoomTitle` | `UIChatRoomTitle.h/.cpp` | Item da lista de salas: título, público/privado, membros/limite e cadeado; duplo clique entra ou pede senha. | [C] |
| `UISubChatMiniWnd` | `UISubChatMiniWnd.h`; `Source/UI/Shortcuts/UIShortCutWnd.cpp` | Botões minúsculos que representam as duas abas de chat recolhidas. | [C] |
| `UIZeroChatWnd.cpp`, `ChatSuggestions.cpp` | (unidades de implementação) | Métodos de `UIBalloonOpenBtn`, `UIDebuffRemoveWnd`, `UIGuild_Storage_Log` e layout/sugestões das janelas de chat. | [C] |

## 9. Mundo: navegação, quests e informação

### `Source/UI/Navigation/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIMiniMapWnd` | `UIMiniMapWnd.h`; `Source/UI/Dialogs/UIEditctrlWnd.cpp` | Minimapa 512×512 do mapa atual: nome e coordenadas no título, marcações de warp, cidades, guilda/party, ícone do jogador, 20 memos e checkboxes de quest/cidade/guilda. | [J] |
| `UIMinimapZoomWnd` | `UIMinimapZoomWnd.h/.cpp`; `UIChooseSellBuyWnd.cpp` | Minimapa ampliado com botões de cidades (`TownInfo`) clicáveis para deslocamento rápido. | [J] |
| `UINavigationV4Wnd` | `UINavigationV4Wnd.h/.cpp`; `UIWindow.cpp` | Navegação "interface3": mapa, busca por monstro/NPC/mapa, lista de resultados, rotas, minimizar/maximizar, ajuda, compartilhar, "encontrar" e avião privado. | [J] |
| `UINavigationHelpWnd` | `UINavigationHelpWnd.h/.cpp` | Ajuda da navegação em visualizador de texto. | [J] |
| `UINavigationroadiconWnd` | `UINavigationV4Wnd.h/.cpp` | Ícone de estrada junto à janela de navegação. | [C] |
| `UINavigationRuideWnd` | `UINavigationV4Wnd.h/.cpp` | Painel lateral "guia de rota" com `routeList`. | [J] |
| `UIPrivateAirplaneWnd` | `UIPrivateAirplaneWnd.h`; `UIWindow.cpp` | Destinos de avião privado e mensagens de falha/pagamento. | [J] |
| `UIRoMapWnd` | `UIRoMapWnd.h/.cpp`, `UINavigationWnd.cpp`, `ShortcutCooldowns.cpp`, `ScreenLine.cpp` | Mapa-múndi em tela cheia: campos, dungeons, nomes/níveis, marcadores Kafra, setas de rota de navio, registros de partido, combo de mundo, busca e rótulos. | [J] |
| `UIChooseWarpWnd` | `UIChooseWarpWnd.h`; `UIChooseSellBuyWnd.cpp` | Escolha de destino de um skill de teleporte a partir de uma lista. | [J] |
| `UIShowWarpWnd` | `UIShowWarpWnd.h/.cpp` | Lista de pontos de warp salvos/memorizados. | [J] |
| `UINavigationWnd` | `UINavigationWnd.h/.cpp` | Versão legada da navegação (abas, histórico de rotas, opções de gates/warps). Não é instanciada no cliente atual. | [D] |
| `NavigationLinkParser`, `UIListBoxNavi`, `UIListBox_NaviSearch`, `UIScrollBar_Navi` | `NavigationLink.h/.cpp`, `UIListBoxNavi.h`, `UIListBoxNaviSearch.h`, `UIScrollBarNavi.h` | Parsing de links de navegação em texto, listas de resultados e barra de rolagem estilizada. | [C] |

Aberturas pelo menu de ícones (`UIMenuIconWnd.cpp:409-420`) e por `EnsureWindow`
(`UIWindowMgr.cpp:5611,5684,6271,6281,6289,6303,6440,6870,7078`).

### `Source/UI/Quest/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIQuestDisplay` | `UIQuestDisplay.h/.cpp` | HUD de missões: até 5 quests ativas com título, resumo truncado e progresso de caçada (monstro, abates/meta). | [J] |
| `CUIRenewQuestUI` | `UIRenewQuestUI.h/.cpp` | Janela de missões com abas (em andamento, recomendada, segura, aguardando), busca, filtros, lista com checkbox "ativo" e "visualização simples". | [J] |
| `CUIOngoingQuestInfo` | `UIOngoingQuestInfo.h/.cpp` | Detalhe da missão ativa: título, data, descrição, progresso de caçada, recompensas (exp base/job e itens) e sprite do NPC com destino navegável. | [J] |
| `CUIRecommendedQuestInfo` | `UIRecommendedQuestInfo.h/.cpp` | Detalhe da missão recomendada: texto descritivo, sprite do NPC e fundo `bg_detail_recommended.bmp`. | [J] |
| `UIRenewQuestWnd` | `UIRenewQuestWnd.h/.cpp` | Versão antiga: 9 linhas com checkboxes, ícones, 4 abas e rolagem. | [J] |
| `UIRenewDetailQuestInfoWnd` | `UIRenewQuestWnd.h/.cpp` | Detalhamento com área de rolagem e botão Fechar. | [J] |
| `UINotifyQuestWnd` | `UINotifyQuestWnd.h`; `UIChooseSellBuyWnd.cpp` | Ícone 43×43 no canto inferior direito que sinaliza notificações de missão. | [J] |
| `UINpcSprWnd`, `UIOngoingQuestScrollWnd`, `UIRenewQuestScrollBar`, `CUIQuestItem`, `CUIQuestList` | headers da própria pasta | Sprite do NPC com link de navegação, áreas de rolagem, barra e itens da lista. | [C] |

### `Source/UI/Monster/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIMonsterInfoWnd` | `UIMonsterInfoWnd.h`; `UIMessageBox.cpp`, `UIFrameWnd.cpp` | "Monster Info": nome, nível, HP, defesa, tamanho, raça, elemento/propriedade e barras de resistência. | [J] |
| `UIMonsterDisplayWnd` | `UIMonsterDisplayWnd.h`; `UIChooseSellBuyWnd.cpp` | Sprite animado do monstro/NPC (`npc\<nome>.spr/.act`) com título. | [J] |

### `Source/UI/AdventureGuide/`, `Source/UI/Achievement/`, `Source/UI/Repute/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `CUIAdventureGuide` | `UIAdventureGuide.h/.cpp`, `UIControl.cpp` | "Guia do Aventureiro": abas de introdução, personagem, missões, monstros e itens, com botões de busca/navegação até o destino no mapa. | [J] |
| `UIAchievementWnd` | `UIAchWnd.h/.cpp` | Conquistas: pontos/nível e medidores, abas de grupos, lista, detalhe com condições, medidores, recompensas com tooltip e botão Receber, resumo de conquistas recentes. | [J] |
| `UIAchTracingWnd` | `UIAchWnd.h/.cpp` | HUD flutuante com até 3 conquistas fixadas, condições marcadas e botões de alternar/abrir. | [J] |
| `UIReputeWnd` | `UIReputeWnd.h/.cpp` | Reputações: lista paginada em 2 colunas, filtro de grupo, busca e pontos em barras de luz (positivo/negativo). | [J] |
| `CUICharacterInfo`, `CUIIntro`, `CUIItem`, `CUIMonster`, `CUIQuest` | `UIAdventureGuide.h/.cpp` | Páginas do guia: ícone de job/nível, banner, listas com busca/navegação. | [C] |
| `UIAchScrollBar`, `UICustomGageBar`, `UIAchListWnd`, `UIAchTab`, `UIAchTV`, `UIToolTipBitmapWnd`, `UIAchViewWnd`, `UIAchUpperWnd`, `UIAchSummaryWnd` | `UIAchWnd.h/.cpp` | Controles internos: rolagem, barras de progresso, lista, abas, visualizador de texto, tooltip e painéis de detalhe/cabeçalho/resumo. | [C] |

### `Source/UI/Events/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UICheckAttendanceWnd` | `UICheckAttendanceWnd.h/.cpp` | Presença diária: período, dias restantes, destaque do dia, grade de recompensas (5 colunas, ícones e "Dia N"), confirmação e banner promocional rotativo. | [J] |
| `UIOpenRoulletteWnd` | `UIOpenRoulletteWnd.h/.cpp` | Botão-ícone 43×43 da roleta; envia `ID_CZ_REQ_OPEN_ROULETTE`. | [J] |
| `UIRoulletteWnd` | `UIRoulletteWnd.h/.cpp` | Roda de prêmios com itens em estágios, seta de progresso, pontos ouro/prata/bronze, botões Iniciar e Resgatar e animações de giro. | [J] |

### `Source/UI/Replay/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UISelectReplayDataWnd` | `UISelectReplayDataWnd.h`; `UIMessageBox.cpp` | Lista de gravações disponíveis, botão de servidor e textos informativos. | [J] |
| `UIReplayControlWnd` | `UIReplayControlWnd.h`; `UIMessageBox.cpp` | HUD de reprodução: play/pause, barra de progresso e textos de status/tempo. | [J] |
| `UIReplayRECControlWnd` | `UIReplayRECControlWnd.h`; `UIMessageBox.cpp` | Controle de gravação: iniciar/parar, tempo, abas, 10 checkboxes de opções e campo de nome de arquivo. | [J] |
| `UIReplayButton`, `UIReplayListBox` | `UIReplayButton.h`, `UIReplayListBox.h` | Botão de reprodução e lista de replays. | [C] |

---

## 10. Configurações, eventos e sistemas

### `Source/UI/GameSettings/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `CUIGameSettingsUI` | `GameSettingsUI.h/.cpp` | Configurações com abas (básico, controle, efeitos, etc., gráficos): skin, volumes BGM/efeito, emblema, spam de Rodex, prioridade de processo, login/logout, API de renderização, adaptador, modo de tela, detalhe de sprite/textura, tela cheia, trilinear e lista de opções com atalhos e descrições. | [J] |
| `UIEscOptionWnd` | `UIEscOptionWnd.h/.cpp` | Menu de ESC com 7 botões (configurações, sair etc.). | [J] |
| `UIHotKeyWnd` | `UIHotKeyWnd.h/.cpp`, `UIWindowFactory.cpp` | Configuração de atalhos: 4 abas de modos, tabela tecla/descrição, detecção de conflitos, paginação e salvar. | [J] |
| `UIHotkeyGuideWnd` | `UIHotkeyGuideWnd.h/.cpp` | Guia gráfico de atalhos: abas com tabelas e desenhos das teclas, inclusive alternativa. | [J] |
| `UIBattleMsgOptionWnd` | `UIBattleMsgOptionWnd.h/.cpp` | Opções de mensagens de batalha: lista rolável de categorias com checkboxes e "marcar todas". | [J] |
| `UIViewCameraInfoWnd` | `UIViewCameraInfoWnd.h/.cpp` | Overlay de depuração com `range`, yaw e pitch da câmera. | [J] |
| `GameSettingsUI::CUIGroup*`, `CUIPage`, `CUIOptionItem`, `CUIComboBox` | `GameSettingsUI.h/.cpp` | Páginas, grupos por assunto (som, gráficos, skin, emblema etc.) e itens de opção. | [C] |

### `Source/UI/Menu/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIMenuIconWnd` | `UIMenuIconWnd.h/.cpp` | Barra flutuante de ícones: status, equip, itens, skill, amigos, guilda, missão, mapa, navegação, opções, gravação, guia de hotkeys, banco, correio, conquistas, dica, cash shop, presença, reputação, guia do aventureiro e tabela de probabilidade. Cada ícone abre a janela correspondente. | [J] |
| `UIMenuIcon` | `UIMenuIconWnd.h/.cpp` | Botão de ícone com tooltip do atalho configurado. | [C] |

### `Source/UI/ProbabilityTable/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `CUIProbabilityTable` | `UIProbabilityTable.h`, `UIProbabilityTable.cpp`, `UIProbabilityTableEvents.cpp` | Tabela de probabilidades: nome do item consultado e lista ordenada de itens com percentuais, campo de busca e realce do termo. Aberta pelo botão de ajuda da janela de compra/identificação. | [J] |

### `Source/UI/Enchant/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `CUIEnchantUI` | `EnchantUI.h`, `UIEnchantUI.cpp` | Encantamento: lista de itens-alvo, abas (normal / upgrade / reset), slots de opções, ingredientes ("possui/requer"), custo e botão Encantar. | [J] |
| `EnchantUI::*` | `EnchantUI.h`, `UIEnchantUI.cpp` | Itens, slots, páginas e subpáginas internas do encantamento. | [C] |

---

## 11. Diálogos e janelas utilitárias

### `Source/UI/Dialogs/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UIMessageBox` | `UIMessageBox.h/.cpp` | Caixa genérica: texto, contagem regressiva e botões configuráveis. Classe base das mensagens do sistema. | [D] |
| `UIMessageBoxAutoreturn` | `UIMessageBoxAutoreturn.h`, `UIMessageBox.cpp` | Mensagem que fecha sozinha após timeout, com barra de progresso. | [J] |
| `UINormalMB` | `UINormalMB.h/.cpp` | Caixa de mensagem comum criada sob demanda: ícone, título e botões. | [J] |
| `UILoadingWnd` | `UILoadingWnd.h`, `UIChooseSellBuyWnd.cpp` | Tela de carregamento com indicação de progresso. | [J] |
| `UIWaitWnd` | `UIWaitWnd.h`, `UIChooseSellBuyWnd.cpp` | Espera com mensagem configurável durante requisições ao servidor. | [J] |
| `UIWaitDBSaveWnd` | ver seção 4 | Espera de gravação no banco. | [D] |
| `UINoticeWnd` | `UINoticeWnd.h/.cpp`, `UIMessageBox.cpp` | Quadro de avisos com rolagem e navegação pela roda do mouse. | [J] |
| `UINoticeConfirmWnd` | `UINoticeConfirmWnd.h`, `UIChooseSellBuyWnd.cpp` | Confirmação de avisos importantes com alvo (`UM_SET_TARGET`). | [J] |
| `UIMenuWnd` | `UIMenuWnd.h`, `UIChooseSellBuyWnd.cpp` | Menu flutuante de contexto ao clicar em jogadores, itens ou NPCs. | [J] |
| `UITransMenuWnd` | `UITransMenuWnd.h/.cpp` | Menu semitransparente com itens e posicionamento dinâmico. | [J] |
| `UIToolTipWnd` | `UIToolTipWnd.h`, `UIChooseSellBuyWnd.cpp` | Balão flutuante com lista de descrições no hover. | [C] |
| `UITipboxWnd` | `UITipboxWnd.h`, `UIChooseSellBuyWnd.cpp` | Guia de dicas pesquisável: lista, texto, animações e busca. | [J] |
| `UITipOfTheDayWnd` | `UITipOfTheDayWnd.h`, `UIChooseSellBuyWnd.cpp` | Dica do dia com visualizador de texto. | [J] |
| `UINoteWnd`, `UINoteWnd_Scroll` | `UINoteWnd.h/.cpp` | Anotações com texto estático e rolagem. | [J] |
| `UIBookWnd` | `UIBookWnd.h`, `UIChooseSellBuyWnd.cpp` | Bloco de notas do jogo: marcadores, paginação e visualizador de texto. | [J] |
| `UISayDialogWnd` | `UISayDialogWnd.h`, `UIChooseSellBuyWnd.cpp` | Diálogo com NPC: texto com tags e botão Próximo. | [J] |
| `UINpcEditDialogWnd` | `UINpcEditDialogWnd.h`, `UIChooseSellBuyWnd.cpp` | Editor de texto enviado a NPC, com tags de item. | [J] |
| `UINpcTextEditDialogWnd` | `UINpcEditDialogWnd.h`, `UIChooseSellBuyWnd.cpp` | Extensão do editor de NPC com tags de item/habilidade e medição de texto. | [J] |
| `UICntWnd` | `UICntWnd.h`, `UIMessageBox.cpp`, `UIFrameWnd.cpp` | Dialog pequeno de contagem/quantidade. | [D] |
| `UIChooseWnd`, `UIChoose3Wnd` | `UIChooseWnd.h/.cpp`, `UIChooseSellBuyWnd.cpp` | Escolha genérica com lista e botões; variante de três opções. | [J] |
| `UIEditctrlWnd` | `UIEditctrlWnd.h/.cpp` | Janela que envolve um controle de entrada de texto livre. | [D] |
| `UINotifyLevelUpWnd` | `UINotifyLevelUpWnd.h`, `UIChooseSellBuyWnd.cpp` | Notificação animada de subida de nível. | [J] |
| `UINotifyJobLevelUpWnd` | `UINotifyJobLevelUpWnd.h`, `UIChooseSellBuyWnd.cpp` | Notificação de subida de nível de job. | [J] |
| `UIRestartWnd` | `UIRestartWnd.h`, `UIChooseSellBuyWnd.cpp` | Confirmação para reiniciar o cliente. | [J] |
| `UIQuitWnd` | `UIQuitWnd.h`, `UIChooseSellBuyWnd.cpp` | Confirmação para sair do jogo. | [J] |
| `UIDisconnectedServerMsgWnd` | `UIDisconnectedServerMsgWnd.h`, `UIChooseSellBuyWnd.cpp` | Aviso de conexão perdida com o servidor. | [J] |
| `UIProhibitListWnd` | `UIProhibitListWnd.h`, `UIChooseSellBuyWnd.cpp` | Lista de palavras proibidas no chat. | [J] |
| `UIAccountLimitedToolWnd` | `UIAccountLimitedToolWnd.h/.cpp` | Busca, adição e remoção de contas limitadas. | [J] |
| `UIRPImageWnd`, `UIRPImageWnd2` | `UIRPImageWnd.h/.cpp`, `UIRPImageWnd2.h/.cpp` | Janela-imagem de fundo em `.tga`; a variante 2 é usada pelo login. | [C] |
| `UIVideoWnd`, `UIVideoSkipButton` | `UIVideoWnd.h/.cpp` | Reprodução de vídeo/cutscene com botão Pular. | [J] |
| `UIWordDisplayWnd` | `UIWordDisplayWnd.h/.cpp` | Texto animado associado a um `aid` (efeitos). | [D] |
| `UITalkboxTrapInputWnd` | `UITalkboxTrapInputWnd.h`, `UIMessageBox.cpp` | Entrada de texto para armadilhas de fala. | [J] |
| `UILocaleTextWnd.cpp` | `UILocaleTextWnd.cpp` | Controles auxiliares localizados do guia de aventura (sub-abas e listas). | [C] |

---

## 12. Aceitações e anti-macro

### `Source/UI/Acceptance/`

Classes declaradas em `UIJoinPartyAcceptWnd.h`, com implementação concentrada em
`UIChooseSellBuyWnd.cpp` (exceções indicadas).

| Classe | O que exibe / faz | Tipo |
|---|---|---|
| `UIChooseSellBuyWnd` | Base das janelas de aceitação: opções de comprar/vender com botões e visualizador. | [J] |
| `UIExchangeAcceptWnd` | Aceitação de troca entre jogadores, com nome do outro personagem. | [J] |
| `UIJoinPartyAcceptWnd` | Convite para party com mensagem e botões Aceitar/Recusar. | [J] |
| `UIJoinFriendAcceptWnd` | Convite para adicionar amigo. | [J] |
| `UIJoinGuildAcceptWnd` | Convite para entrar em guilda. | [J] |
| `UIAllyGuildAcceptWnd` | Solicitação de aliança entre guildas. | [J] |
| `UICoupleAcceptWnd` | Pedido de casal/noivado. | [J] |
| `UIBabyAcceptWnd`, `UIBabyAcceptWnd2` | Aceitação de adoção de filho (dois fluxos). | [J] |
| `UIMixAcceptWnd` | Confirmação de mistura/síntese de itens. | [J] |
| `UIStarPlaceAcceptWnd` | Confirmação de posicionamento de "estrela", com local. | [J] |
| `UIYourItemWnd` | Item do jogador durante uma negociação. | [J] |
| `UIAutoMessageWnd` | Configuração de mensagem automática de resposta. | [J] |

### `Source/UI/Macro/`

| Classe | Arquivos | O que exibe / faz | Tipo |
|---|---|---|---|
| `UICaptchaPreviewWnd` | `UICaptchaPreviewWnd.h/.cpp` | Prévia da imagem CAPTCHA enviada pelo servidor. | [J] |
| `UICaptchaRegisterWnd` | `UICaptchaRegisterWnd.h/.cpp` | Cadastro do CAPTCHA: imagem, combo, campo e botões. | [J] |
| `UIMacroDetectorWnd` | `UIMacroDetectorWnd.h/.cpp` | Detector de macro com contagem regressiva e imagem CAPTCHA. | [J] |
| `UIMacroBlackListCheckWnd` | `UIMacroBlackListCheckWnd.h/.cpp` | Verificação anti-macro por teclado numérico embaralhado. | [J] |
| `CUIMacroReport` | `UIMacroReport.h/.cpp` | Formulário de denúncia de macro: opções, caixa de texto e envio. | [J] |
| `UIMacroUserInfoWnd` | `UIMacroUserInfoWnd.h/.cpp` | Informações do usuário sinalizado: edição, checkboxes, rádios e rolagem. | [J] |
| `UIMacroReporterWnd` | `UIMacroUserInfoWnd.h/.cpp` | Lista de atores sinalizados, validação e envio do pacote de denúncia. | [J] |
| `UICaptchaImage` | `Source/UI/Buttons/UIBmpRadioBtn.h/.cpp` | Imagem do CAPTCHA com hover/clique. | [C] |
| `MacroReporterEntry`, `MacroReporterState` | `UIMacroUserInfoWnd.h` | Dados de uma entrada e estado persistido da denúncia. | [C] |

---

## 13. Controles reutilizáveis

Estes diretórios não contêm janelas completas, mas os controles filhos usados para
compor as janelas das seções anteriores.

| Diretório | Controles | Uso |
|---|---|---|
| `Source/UI/Lists/` | `UIListBox`, `UIListBoxEx`, `UIListBoxID`, `UITagListBox`, `UITreeView`, `UIScrollBar`/`UIVScrollBar`/`UIScrollWnd`, `UIDropDownBox`, `UIComboBox`/`Ex`/`V2Wnd`/`DefWnd`, `UIChatHisBox`, `TableBox`, `UIMemberListBox` | Listas, árvores, combos, histórico de chat e barras de rolagem. |
| `Source/UI/Buttons/` | `UIButton`, `UIBasicButton`, `UIBitmapButton`, `UIBmpTextButton`, `UICheckBox`, `UIRadioBtn`/`UIRadioButton`, `UISlotBmpButton`, `UIColorButton`, `UITextButton`, `UIBalloonOpenBtn`, `UINaviLinkButton`, `UIMiniBtnWnd`, `UINoneVisibleButton`, `UITagButton` | Botões, checkboxes, rádios, slots e botões de link. |
| `Source/UI/Text/` | `UIStaticText`, `UITextViewer`, `UITagTextViewer`, `UIStaticText_LF`, `TextMarkup`, `TextWrapping`, `PixelTextWrapping`, `TextTags`, `ColoredText`, `UIBalloonText`, `UINameBalloonText`, `UITransBalloonText`, `UIBroadcastBalloon` | Texto estático, visualizadores com tags/markup, quebra de linha, cores e balões. |
| `Source/UI/Edit/` | `UIEditCtrl`, `UIEditBoxEx`, `UIEditCtrl_Currency`, `UIWhisperEditCtrl`, `UIItemTagCtrl`, `UICandidateWnd`, `EditViewport`, `EditTextState`, `UIEditPaint.inl` | Campos de edição, moeda, sussurro, tags de item e candidatos do IME. |
| `Source/UI/Layout/` | `CSnapMgr`, `SnapObject`, `SnapRectangle`, `WindowGeometry`, conversões de coordenadas | Encaixe entre janelas, geometria e conversão de coordenadas de tela. |

---

## 14. Pontos de extensão para plugin

1. **Criação de janelas** — hook em `UIWindowMgr::EnsureWindow(int id)`
   (`Source/UI/Window/UIWindowMgr.cpp:4639`) intercepta qualquer janela no momento da
   criação; é o ponto mais amplo para trocar uma janela existente por uma versão moderna.
2. **Registro de novas janelas** — `Singleton<CUIRegisterMgr>::GetInstance()->Register(key, factory)`
   (`CUIRegisterMgr.h:10`, `Register` em `UIControl.cpp:3457`). As janelas nativas no estilo
   `CUI...` já usam esse mecanismo com IDs 10001..10033 (ex.: `GameSettingsUI.cpp:2022-2026`,
   `UIRenewQuestUI.cpp:1254-1258`). Um plugin pode registrar seus próprios IDs sem tocar no
   `switch` de `EnsureWindow`.
3. **Abertura/foco** — `ToggleWindow`, `ShowWindowById`, `SetFocus`, `RunModal` e as mensagens
   `UIM_*` / `UM_*` (`UIEnums.h:378-392` e `:4+`) são a interface pública para integrar uma
   janela ao fluxo do jogo.
4. **Aparência** — o cliente já redireciona texturas por skin: `CSkinMgr::Resolve()`
   (`Source/Resource/Bitmap/TextureNames.cpp:33`), paleta em `SkinPalette.cpp:8` e aplicação
   em `CUIFrameWnd::RefreshSkinColors()` (`FrameSkin.cpp:51`). Um pacote em `.\skin\` substitui
   a arte sem alterar código; a interface de notificação é `WindowNotifications::Notify()`
   (`WindowNotifications.h:4`).
5. **Persistência** — `CUIRegisterMgr::Load()` (`UIControl.cpp:3505`) lê
   `savedata\UIInfo.lua` e aplica posição/tamanho; `SaveTemporary()` (`:3420`) grava
   `savedata\UIInfo.temp` em Base64. Um plugin deve integrar-se a esse ciclo para lembrar
   a posição de suas janelas.
6. **Encoding de texto (pendente, não implementado)** — o cliente hoje decide a codificação
   de forma implícita em `LuaScript.cpp`, `LuaFileOperations.cpp`, `MessageTable.cpp`,
   `CommonObject.cpp` e `ClientInfo.cpp`. O desenho acordado é um manifesto explícito
   `data\text_encoding.ini` (padrão `raw`, BOM usado apenas para remoção, `.lub` nunca
   transcodificado, `g_textCodePage` inalterado), sem detecção heurística: UTF-8 válido não
   implica que o arquivo seja UTF-8, e uma heurística corromperia arquivos legados ANSI1252 /
   EUC-KR / criptografados. Nenhum código foi escrito ainda; aguarda aprovação.

> **Atenção**: as janelas `CUI...` registradas por fábrica e as janelas clássicas do `switch`
> convivem. Ao modernizar uma janela clássica, é necessário garantir que os pontos de chamada
> que usam `WID_*` continuem encontrando a janela substituta, seja pelo hook em `EnsureWindow`
> seja por um ID de fábrica registrado.
