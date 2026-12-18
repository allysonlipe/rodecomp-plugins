# Análise do Projeto — `rodecomp-Plugin_Project`

> Workspace local de modding/plugins para o cliente **Ragnarok Online (Ragexe 2026-02-19, x86, MSVC v142 14.29.30133)**, baseado em uma base decompilada/matching.  
> Aqui você desenvolve mods (substituição de código e/ou patches binários), organiza perfis e compila um executável customizado.

---

## Sumário

- [Visão geral](#visão-geral)
- [Pré-requisitos](#pré-requisitos)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Sistema de mods](#sistema-de-mods)
  - [Manifesto (`mod.json`)](#manifesto-modjson)
  - [Resolução e merge de mods](#resolução-e-merge-de-mods)
  - [Perfis](#perfis)
  - [Patches binários](#patches-binários)
- [Build do executável](#build-do-executável)
  - [Compilar com `build_exe.py`](#compilar-com-build_exepy)
  - [Toolchain](#toolchain)
  - [Gerar arquivos para IDE](#gerar-arquivos-para-ide)
  - [Bootstrap de toolchain local](#bootstrap-de-toolchain-local)
- [Gerenciador de mods (GUI)](#gerenciador-de-mods-gui)
- [Depuração em runtime](#depuração-em-runtime)
- [Saídas e artefatos gerados](#saídas-e-artefatos-gerados)
- [Boas práticas e observações](#boas-práticas-e-observações)

---

## Visão geral

O projeto reúne a base do cliente e um ecossistema para criar e aplicar modificações locais de forma controlada.

| Componente | Onde fica | Função principal |
|---|---|---|
| **Base do cliente** | `Source/`, `Recovered/`, `data/` | Código-fonte e metadados de compilação (`compile.json`) |
| **Mods** | `mods/` | Manifestos, fontes, patches e perfis de mods |
| **Loader de mods** | `scripts/mods/loader.py` | Descobre, valida, resolve e mescla mods |
| **Build** | `scripts/exe/build_exe.py` | Compila, linka e pós-processa o executável |
| **Pós-processamento** | `scripts/exe/postprocess.py`, `scripts/exe/patches/` | Aplica patches binários core e de mods |
| **IDE** | `scripts/exe/gen_ide.py` | Gera solução/projeto e `compile_commands.json` |
| **Gerenciador** | `scripts/manager.py` | Interface gráfica para perfis, opções e build |
| **Toolchain local** | `scripts/setup/bootstrap_local.py` | Prepara/copia toolchain para `tools/toolchain` |

> **Importante:** alterações em mods/perfis geralmente só passam a valer no executável após uma nova compilação.

---

## Pré-requisitos

Para usar o projeto (gerenciar mods e compilar o executável), você precisa de:

| Requisito | Obrigatório para | Observações |
|---|---|---|
| **Python 3** | Scripts do projeto (`manager.py`, `build_exe.py`, `gen_ide.py`, etc.) | Recomendado Python 3.10+ (testado/compatível com versões recentes como 3.14). Verifique com `python --version`. |
| **Tkinter** (biblioteca padrão do Python) | Gerenciador gráfico (`scripts/manager.py`) | Normalmente já vem com o Python no Windows. Se faltar, reinstale o Python incluindo Tcl/Tk. |
| **Toolchain de compilação (MSVC v142 + Windows SDK 10.0.19041.0)** | Build do executável | Necessária para compilar/linkar com `scripts/exe/build_exe.py`. Em algumas cópias do projeto ela já pode estar incluída em `tools/toolchain` (uso local/repositório); caso contrário, pode ser configurada via `--toolchain`/`RODECOMP_TOOLCHAIN`, `.td/config.json`, Visual Studio/Build Tools ou `scripts/setup/bootstrap_local.py`. Veja [Toolchain](#toolchain). |
| **Windows** (recomendado) | Build nativo e uso do gerenciador | O pipeline foi pensado para toolchain MSVC/Windows; há suporte a execução via Wine em alguns cenários de toolchain, mas o fluxo principal é em Windows. |
| **Visual Studio / VS Code (opcional)** | Edição e depuração com IDE | Use `scripts/exe/gen_ide.py` para gerar solução/projeto e `compile_commands.json`. |
| **Git (opcional)** | Controle de versão/sincronização do repositório | Útil para atualizar a base do projeto; não é requisito para compilar mods localmente. |

### Dependências Python
- Os scripts do projeto utilizam principalmente a **biblioteca padrão** do Python.
- **Não há `requirements.txt`** no repositório no momento e, em geral, **não é necessário instalar pacotes via `pip`** para o uso básico (manager e build).

### Verificação rápida
```sh
python --version
python -c "import tkinter; print('tkinter ok')"
```

Se o `tkinter` não estiver disponível, o build por linha de comando (`scripts/exe/build_exe.py`) ainda pode ser usado normalmente, mas o gerenciador gráfico não abrirá.

---

## Estrutura do repositório

| Caminho | Descrição |
|---|---|
| `Source/` | Código-fonte C/C++ do cliente (unidades do build) |
| `Recovered/` | Unidades/headers auxiliares recuperados usados no build do exe |
| `data/compile.json` | Unidades e flags/shapes de compilação |
| `mods/` | Mods locais (`<id>/mod.json`, fontes, patches, etc.) |
| `mods/profiles/` | Perfis com mods habilitados e opções (`<nome>.json`) |
| `scripts/exe/build_exe.py` | Pipeline de compilação, link e pós-processamento |
| `scripts/exe/postprocess.py` | Aplicação de patches binários |
| `scripts/exe/patches/` | Patches binários core (`0001_*.py`, ...) |
| `scripts/exe/imports/` | Definições de importação (`.def`) de DLLs |
| `scripts/exe/gen_ide.py` | Geração de arquivos para Visual Studio/clangd |
| `scripts/mods/loader.py` | Descoberta, resolução, validação e merge de mods |
| `scripts/manager.py` | Gerenciador gráfico de mods e build |
| `scripts/setup/bootstrap_local.py` | Bootstrap de toolchain local |
| `build/` | Saída gerada (exe, pdb, map, objetos, projetos, logs) |
| `PLUGINS.md`, `PLUGINS_CRIADOS.md` | Listas de plugins/mods do projeto |

---

## Sistema de mods

### Manifesto (`mod.json`)

Cada mod fica em `mods/<id>/` e é descrito por `mod.json`.

**Campos comuns:**

| Campo | Descrição |
|---|---|
| `id` | Identificador estável do mod |
| `name` | Nome de exibição |
| `version` | Versão do mod |
| `description` | Descrição do que o mod faz |
| `config` | Configuração opcional para o manager (`prompt_on_select`, `defaults`) |
| `compile` | Regras de compilação/substituição de unidades e ajustes de build |
| `binary_patches` | Scripts de patch binário do mod |
| `requires` / `conflicts` | Dependências e conflitos entre mods |
| `source_patches` | Patches de código-fonte (quando aplicável) |

**Dentro de `compile` (principais opções):**
- `replace_units`: substitui uma unidade original por um arquivo do mod.
- `add_units`: adiciona novas unidades ao build.
- `exe_only_units`: unidades específicas do build do executável.
- `extra_include_dirs`, `defines`: includes e macros adicionais.
- `prelude_dirs`, `prelude_overrides`: ajustes de preludes por unidade.
- `extra_import_defs`, `extra_link_inputs`: entradas extras de import/link.

**Exemplo simplificado:**
```json
{
  "id": "meu-mod",
  "name": "Meu mod",
  "version": "1.0.0",
  "description": "O que o mod altera.",
  "compile": {
    "replace_units": {
      "Source/Exemplo.cpp": "src/Exemplo.cpp"
    }
  }
}
```

### Resolução e merge de mods

Implementado em `scripts/mods/loader.py`.

- **Descoberta:** lê `mods/*/mod.json` e valida IDs.
- **Perfis:** carrega mods habilitados e opções de `mods/profiles/<nome>.json`.
- **Validação:** detecta mod inexistente, duplicado, `requires` ausente e `conflicts`.
- **Plano de build:** monta a lista final de mods, patches, unidades, includes, defines, preludes e entradas extras.
- **Merge automático de `replace_units`:** se vários mods alteram a mesma unidade, o loader tenta mesclar as mudanças **quando não há sobreposição** nas regiões modificadas.
- **Conflito:** se houver sobreposição/conflito real (ou conflito de provisão/prelude/patch), a resolução falha com erro.

### Perfis

Arquivos em `mods/profiles/<nome>.json`:

```json
{
  "enabled": ["mod-a", "mod-b"],
  "options": {
    "custom-window-title": { "title": "Meu Ragnarok" }
  }
}
```

- `enabled`: ordem/lista de mods habilitados.
- `options`: configurações específicas por mod (usadas pelo manager).

### Patches binários

- **Core:** `scripts/exe/patches/[0-9][0-9][0-9][0-9]_*.py`
- **Mods:** definidos em `binary_patches` no `mod.json`

Os patches seguem a convenção `apply(image) -> str` (usada por `scripts/exe/postprocess.py`) e são aplicados no executável após o link (salvo quando desativados por opção).

---

## Build do executável

### Compilar com `build_exe.py`

Script principal: `scripts/exe/build_exe.py`

**Pipeline:**
1. **Compile** — unidades de `data/compile.json` + unidades/mods do plano (build incremental, com cache de objetos em toolchains nativas).
2. **Link** — gera `Ragexe.exe`, `Ragexe.pdb` e `Ragexe.map`.
3. **Postprocess** — aplica patches binários core e/ou de mods.

**Uso básico:**
```sh
python scripts/exe/build_exe.py
```

**Opções mais usadas:**

| Opção | O que faz |
|---|---|
| `--out <dir>` | Define diretório de saída (padrão: `build/exe`) |
| `--jobs <n>` | Número de compilações em paralelo |
| `--mods-dir <dir>` | Diretório de mods (padrão: `mods`) |
| `--profile <nome>` | Usa perfil de `mods/profiles/<nome>.json` |
| `--mods <id1,id2,...>` | Habilita mods explicitamente (sobrepõe perfil) |
| `--toolchain <dir>` | Usa uma toolchain específica |
| `--local-only` | Não tenta baixar/instalar toolchain automaticamente |
| `--link-only` | Reaproveita objetos existentes (relink + patch) |
| `--no-postprocess` | Não aplica patches binários |
| `--no-core-patches` | Ignora patches core de `scripts/exe/patches` |
| `--force-multiple` | Permite link com definições duplicadas (`/FORCE:MULTIPLE`) |

**Exemplos:**
```sh
python scripts/exe/build_exe.py --mods-dir mods --profile default
python scripts/exe/build_exe.py --mods runtime-trace
python scripts/exe/build_exe.py --link-only
python scripts/exe/build_exe.py --no-postprocess
```

### Toolchain

O build requer **MSVC v142 (14.29.30133)** e **Windows SDK 10.0.19041.0**. Em cópias que já incluem `tools/toolchain`, o build pode usá-la automaticamente (toolchain local do repositório). Caso contrário, é necessário apontar/instalar uma toolchain compatível. A busca ocorre, em geral, nesta ordem:

1. `--toolchain <dir>` ou variável `RODECOMP_TOOLCHAIN`
2. `tools/toolchain` (local no repositório)
3. `.td/config.json` (se disponível)
4. Instalação do Visual Studio/Build Tools detectada via `vswhere`

**Variáveis úteis:** `RODECOMP_OFFLINE`, `RODECOMP_OBJECT_CACHE`, `TD_COMPILE_SLOTS`.

### Gerar arquivos para IDE

Script: `scripts/exe/gen_ide.py` (gera arquivos em `build/`, ignorados pelo git).

**Arquivos gerados:**
- `build/Ragexe.sln`, `build/Ragexe.vcxproj` (+ filtros): projeto "Makefile" que chama `build_exe.py` (Build/Rebuild/Clean) e inicia `build/exe/Ragexe.exe` no Debug.
- `build/editor-x86/compile_commands.json`: comandos por unidade para clangd/VS Code/CLion.

**Uso:**
```sh
python scripts/exe/gen_ide.py
python scripts/exe/gen_ide.py --profile default
python scripts/exe/gen_ide.py --mods runtime-trace
```

> Regenere após mudanças em `data/compile.json`, sincronizações ou alterações relevantes de mods/flags.

### Bootstrap de toolchain local

Script: `scripts/setup/bootstrap_local.py`  
Copia uma toolchain existente para `tools/toolchain` (padrão) e gera `tools/toolchain.lock.json`.

```sh
python scripts/setup/bootstrap_local.py
python scripts/setup/bootstrap_local.py --source <dir-da-toolchain>
python scripts/setup/bootstrap_local.py --dest tools/toolchain
```

---

## Gerenciador de mods (GUI)

Script: `scripts/manager.py`

**Como executar:**
```sh
python scripts/manager.py
```

**Principais funções:**
- **Mods e perfis:** listar/ativar/desativar mods, selecionar perfil, salvar e carregar perfis.
- **Carregamento automático:** ao trocar o perfil no combobox, o perfil é carregado automaticamente.
- **Configuração de mods (quando aplicável):**
  - `custom-window-title`: define/aplica título da janela.
  - `custom-icon`: seleciona `.ico` e aplica/regenera recurso conforme ambiente.
  - `grfs-embedded`: edita/aplica a ordem/lista de GRFs embutidos.
- **Toolchain e build:** exibe informações da toolchain, executa o build e mostra logs/progresso.
- **Atalhos úteis:** abertura da pasta do executável gerado (`build/exe`).

> O manager aplica opções/configurações nos arquivos dos mods/perfis; para refletir no jogo, é necessário recompilar.

---

## Depuração em runtime

**Mod:** `runtime-trace` (Rastreamento de runtime / debug, v0.2)

- **Arquivo de log:** `runtime_trace.log` (gerado no diretório de execução do cliente).
- **O que registra (em um único log, com timestamp):**
  - **Transições de modo (`ModeMgr`)**: estados/nomes de mapa (`state/nextState/modeName/nextModeName`), criação de `CLoginMode`/`CGameMode`, início/fim de `Initialize`, `Run`, `End` e `delete`.
  - **Login**: lifecycle de `CLoginMode`, envio de `CH_SELECT_CHAR`/`CZ_ENTER2` e recebimento de `ZC_ACCEPT_ENTER`/`ZC_ACCEPT_ENTER2`.
  - **Jogo/mapa**: lifecycle de `CGameMode` (incluindo mapa em `Initialize`/`Run`/`End`), `OnChangeState`, `ChangeZoneServer` e `ReceiveMapMove`.
  - **Pacotes-chave de mapa/entrada**: `ZC_NPCACK_MAPMOVE`, `ZC_NPCACK_SERVERMOVE`, `ZC_ACCEPT_ENTER`, `ZC_RESTART_ACK`.
- **Uso recomendado:**
  1. Ative **preferencialmente apenas** o mod `runtime-trace` para coleta mais limpa (ele substitui `ModeMgr.cpp`, `LoginMode.cpp`, `GameMode.cpp` e `GameModePackets.cpp`, podendo conflitar com outros mods que usem as mesmas unidades).
  2. Recompile e reproduza o problema (ex.: entrar com personagem específico ou teleportar para Prontera).
  3. Analise a **última sequência de eventos** no `runtime_trace.log` para identificar a fase/ponto da falha (transição, pacote, troca de mapa, execução do modo de jogo etc.).
- **Atenção:** mod de diagnóstico (speculativo). Desative após coletar o log.

---

## Saídas e artefatos gerados

| Saída | Descrição |
|---|---|
| `build/exe/Ragexe.exe` | Executável final (linkado e pós-processado) |
| `build/exe/Ragexe.pdb` | Símbolos de depuração |
| `build/exe/Ragexe.map` | Mapa de linkagem |
| `build/exe/link.log` | Log do linker |
| `build/mod_merged/` | Fontes mesclados automaticamente (mesma unidade, alterações sem conflito) |
| `runtime_trace.log` | Log de runtime gerado pelo mod `runtime-trace` (na pasta de execução) |

---

## Boas práticas e observações

- **Recompile após mudanças:** mods, opções e perfis afetam o build; um executável já gerado não muda ao desmarcar mods.
- **Teste de forma isolada:** ao investigar crashes ou regressões, habilite poucos mods por vez (idealmente um).
- **Conflitos de `replace_units`:** o merge automático só funciona quando as alterações não se sobrepõem; conflitos exigem ajuste manual.
- **Base limpa:** se houver suspeita de estado inconsistente, restaure uma base limpa e recompile antes de validar.
- **`data/compile.json` é canônico:** o build e a geração de IDE dependem das unidades/flags definidas nele.
- **Patches binários:** devem seguir a API `apply(image) -> str` usada pelo pós-processamento.
- **Sem execução automática de testes pelo agente:** valide compilação/execução localmente no seu ambiente.