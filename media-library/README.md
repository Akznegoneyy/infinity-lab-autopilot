# INFINITY LAB — Biblioteca de mídia

Esta pasta organiza fotos e vídeos de uso editorial no pipeline. Não é um espelho de toda a internet: o acervo cresce por tema, com arquivos selecionados, licença conferida e crédito preservado.

## Categorias
- animals/ — animais e vida selvagem
- nature/ — paisagens, clima e fenômenos naturais
- science/ — ciência, laboratório e experimentos
- space/ — astronomia e exploração espacial
- ocean/ — oceanos e vida marinha
- technology/ — tecnologia, robótica e indústria
- human-body/ — corpo humano e saúde educativa
- history-culture/ — história, patrimônio e cultura
- geography/ — geografia e ambientes
- food-agriculture/ — alimentos e agricultura
- transport/ — transportes e engenharia
- general/ — imagens de apoio não específicas

Cada categoria terá subpastas images/ e videos/. Arquivos só entram depois de:
1. conferir que o conteúdo visual corresponde ao tema;
2. verificar licença e condições de reutilização;
3. registrar autor, licença, URL da página original e data de coleta;
4. evitar duplicatas e arquivos muito grandes.

## Fontes prioritárias
- Wikimedia Commons: arquivos com licenças livres ou domínio público; conferir a página individual do arquivo.
- Internet Archive: usar apenas itens cuja licença e metadados do arquivo confirmem reutilização permitida; não presumir que todo o acervo seja livre.

## Limites operacionais
Não baixar em massa “tudo” de todos os temas. O volume é ilimitado e muitas páginas têm direitos diferentes. A biblioteca será abastecida de forma incremental com itens relevantes para roteiros reais. O pipeline deve continuar buscando mídia quando o acervo local não tiver correspondência suficiente.

## Manifesto
O arquivo `manifest.json` registra cada item local com: `id`, `category`, `type` (image/video), `path`, `title`, `creator`, `license`, `source_url`, `downloaded_at`, `sha256`.
