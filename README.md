# Móveis Leves — plugin para Revit 2026

Importa móveis do **3D Warehouse** (`.zip`, `.dae`, `.obj`) já simplificados e os transforma em
**famílias Revit com sólidos nativos**, cada elemento (almofada, pés, edredom…) com seu próprio
parâmetro de **Material** editável em *Editar tipo → Materiais e acabamentos*.

## Como funciona

1. **`scripts/dae_para_obj.py`** (Blender headless) converte o COLLADA em OBJ, marcando cada
   elemento do modelo original (`E001_part_N`) e gravando um `.elements.json` com os nomes.
2. **`scripts/simplificar_modelo.py`** (Blender headless) processa elemento por elemento:
   Solidify em peças abertas/finas → remesh por voxel → Decimate com orçamento de faces
   proporcional à área e ao detalhe original → limpeza "segura para o Revit" (arestas curtas,
   faces finas, ângulos agudos, bordas abertas). Se sobrar problema, aumenta o detalhe
   automaticamente. Gera também triangulações alternativas (`*_altN.obj`).
3. **Plugin C#** (`src/MoveisLeves`) lê o OBJ, cria `FreeFormElement`s via
   `TessellatedShapeBuilder` (tentando as alternativas quando o Revit rejeita uma peça),
   cria um parâmetro de material **de tipo** por elemento e importa como malha só o que
   não virou sólido. Log em `revit_solidos_log.txt`.

## Requisitos

- Revit 2026 (qualquer build — compilado contra a API 2026.0 / .NET 8)
- Blender instalado (o plugin encontra o `blender.exe` sozinho; não precisa de Python)
- Para compilar: .NET SDK 8 ou superior

## Compilar e empacotar

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

Gera `dist\MoveisLeves_Plugin\` e `dist\MoveisLeves_Plugin.zip`.

## Release automática

O workflow `.github/workflows/release.yml` compila o plugin no GitHub e publica uma Release
com o zip sempre que uma tag `v*` é enviada:

```powershell
git tag v1.0.1
git push origin v1.0.1
```

O zip fica em **Releases** no GitHub (`MoveisLeves_Plugin_v1.0.1.zip`).

## Instalar

Descompacte o zip, feche o Revit e rode **`INSTALAR.bat`**. Ao abrir o Revit aparece a aba
**Móveis Leves**.

## Estrutura

```
src/MoveisLeves/   plugin (App, ImportCommand, NativeGeometry, Forms, Settings, ícones, .addin)
scripts/           scripts Blender (conversão e simplificação)
installer/         INSTALAR.bat
tools/dynamo/      scripts Dynamo de diagnóstico de desempenho e grupos do modelo
build.ps1          compila e monta o pacote
```
