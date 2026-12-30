# INFINITY LAB AUTOPILOT

Automação de produção de vídeos curtos do canal INFINITY LAB IA.

## Regras aprovadas
- 1 vídeo por dia; duração final de 30 segundos.
- Formato vertical 1080x1920 (9:16).
- Roteiro original em português brasileiro, com tema verificável.
- 5 cenas visuais diferentes; priorizar filmagens reais licenciadas e correspondentes ao roteiro.
- Narração masculina neural em PT-BR (Kokoro-82M), legendas dinâmicas, trilha original e mixagem.
- Priorizar serviços gratuitos; não usar vidIQ nem consumir créditos pagos.
- Destinos: YouTube Shorts e TikTok.
- Publicação bloqueada até aprovação explícita do usuário.

## Pipeline atual
1. Gemini gera roteiro estruturado.
2. Validação do JSON, duração textual e cinco consultas visuais únicas.
3. Busca e validação de filmagens licenciadas no Internet Archive.
4. Renderização vertical com Kokoro, legendas, trilha e mixagem.
5. Validação técnica do MP4: duração, resolução e áudio.
6. Upload do artefato de produção/diagnóstico para GitHub Actions (retenção de 30 dias).

## Execução
- Workflow: https://github.com/Akznegoneyy/infinity-lab-autopilot/actions/workflows/daily-script.yml
- Painel: https://akznegoneyy.github.io/infinity-lab-autopilot/
- Repositório: https://github.com/Akznegoneyy/infinity-lab-autopilot

## Pendências conhecidas
- Confirmar visualmente a qualidade de um novo MP4 gerado com o pipeline corrigido.
- Implementar fila persistente de aprovação com acesso ao MP4.
- Implementar publicação YouTube + TikTok somente após aprovação.
- Confirmar o alinhamento do rótulo da marca Metricool com INFINITY LAB (o TikTok @1nfinity.lab e um canal YouTube aparecem conectados).
- Importar analytics gratuitos e alimentar seleção de temas.
- Implementar armazenamento persistente e recuperação de falhas.
- Verificar sincronização precisa das legendas com a fala; atualmente a temporização é estimada pela distribuição de palavras.

## Segurança e custos
Não colocar senhas, tokens ou chaves no código. Credenciais devem ficar em secrets seguros do GitHub ou conexões oficiais. Não publicar automaticamente sem aprovação. Não declarar sucesso sem validar o arquivo gerado e a resposta da plataforma.
