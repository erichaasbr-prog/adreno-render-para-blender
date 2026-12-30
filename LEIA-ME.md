# Adreno Render para Blender

Motor de render para o Blender que usa o ray tracing por hardware das GPUs Adreno (notebooks Snapdragon X, Windows em ARM). Faz o **render final** (F12, animação e linha de comando). Não substitui a visualização na janela 3D: ali, o Blender continua usando o EEVEE. [Read in English](README.md).

![Cartela de teste: este motor à esquerda, Cycles à direita](docs/demo.png)

*Cartela de teste com 200 amostras, sem remoção de ruído. À esquerda, este motor. À direita, o Cycles na CPU.*

Foi testado **só** na Adreno X1-45, com Windows 11 e Blender 5.3.1. Outras GPUs Adreno com `VK_KHR_ray_query` podem funcionar, mas não foram testadas.

## Instalar

1. Baixe `adreno_render-<versão>.zip` em Releases, arraste para dentro do Blender e confirme. Se preferir: Edit → Preferences → Get Extensions → seta no canto → Install from Disk.
2. Na aba Render, em Render Engine, escolha **Adreno (ray tracing)**.
3. F12.

Para remover: Preferences → Add-ons → Adreno Render → Uninstall. Suas cenas não são alteradas por instalar ou remover; só o motor escolhido e os ajustes abaixo ficam gravados na cena quando você a salva.

## Ajustes

| Ajuste | Padrão | Para que serve |
|---|---|---|
| Amostras | 384 | Mais amostras, menos ruído, mais tempo |
| Remover ruído | ligado | Open Image Denoise, o mesmo do Cycles |
| Semente | 0 | Troca o padrão do ruído; o relógio varia a semente a cada quadro |
| Caminhos da luz | os do Cycles | O plugin lê os limites de rebatimentos que já estão na cena |

Materiais, luzes, câmera e gerenciamento de cor são os que já estão na cena.

O plugin fala português e inglês, e segue o idioma do Blender. Para usar português com o Blender em inglês, escolha em Preferences → Add-ons → Adreno Render → Language.

## Linha de comando

```
blender --background cena.blend --engine ADRENO_RT --render-output C:\saida\imagem --render-frame 1
```

## O que ele entende

- **Superfícies:** Principled (cor, metal, rugosidade, transmissão, emissão, alfa, relevo por Bump), Diffuse, Glossy, Glass, Emission, Transparent, Translucent misturado a Diffuse ou Principled.
- **Texturas:** imagem (plana e caixa), ruído, onda, tijolo, xadrez, gradiente, rampa de cores, misturas, contas, mapeamento, cor de vértice, grupos de nós.
- **Luzes:** ponto, spot, sol, área (todas as formas, com abertura do facho), superfícies que emitem luz, cor de fundo.
- **Câmera:** perspectiva e ortográfica, deslocamento, foco, recorte por borda, fundo transparente.

## O que ele não faz

Quando a cena usa algo desta lista, o plugin aproxima ou ignora:

- Com aviso: volumes, cabelo, nuvens de pontos, dispersão sob a superfície, verniz (coat), sheen, anisotropia, Normal Map, deslocamento, imagem HDRI no mundo (usa a cor média), textura ligada em rugosidade ou metal, Voronoi e outros nós fora da lista acima, desfoque de movimento, câmera panorâmica.
- Sem aviso: só sai a imagem final, sem passes separados (profundidade, Cryptomatte etc.); imagens são reduzidas ou ampliadas para 2048 × 2048.

Limites por cena: 4096 materiais, 170 luzes e cerca de 2,8 milhões de triângulos.

## Velocidade

Medida na Adreno X1-45 com cenas de teste de 5 mil a 850 mil triângulos: de 7 a 15 milhões de amostras por segundo. Uma imagem de 1920 × 1200, de uma cena com 45 mil triângulos e 384 amostras, leva 89 segundos do F12 ao arquivo salvo, já com a remoção de ruído.

## Privacidade e segurança

O plugin não usa a rede. Durante o render, ele grava a cena e a imagem na pasta temporária e as apaga no fim. O trabalho na GPU roda em um programa separado, então uma falha do driver não derruba o Blender. Se a GPU parar, o render recomeça uma vez, com menos carga.

## Recompilar

`empacotar.ps1` compila o motor (Rust, sem bibliotecas externas) e monta o zip. Precisa do Rust para `aarch64-pc-windows-msvc` e do Blender 5.3 para ARM64, que já traz o compilador dos shaders.

- `motor\shaders`: as sete etapas que rodam na GPU
- `motor\src`: o programa que conversa com o driver Vulkan
- `blender`: a parte em Python, que lê a cena e mostra o progresso
- `testes`: comparações com o Cycles e o uso no dia a dia; as primeiras linhas de cada arquivo dizem como chamá-lo

## Licença

GPL-3.0-or-later (veja [LICENSE](LICENSE)), sem garantia. [CREDITS.md](CREDITS.md) lista os métodos e o código em que este trabalho se apoia.

Adreno, Snapdragon e Qualcomm são marcas da Qualcomm Incorporated. Blender é marca da Blender Foundation. Este é um projeto independente, sem vínculo, patrocínio ou aval de nenhuma das duas; os nomes só indicam com o que ele funciona.

Desenvolvido com a ajuda de um assistente de IA (Claude, da Anthropic).
