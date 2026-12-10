# Plano 0011 — Busca segura, filtros e abertura no contexto

**Status:** concluído

## Problemas encontrados

- O trecho destacado (`snippet`) da busca era inserido como HTML sem escape: uma mensagem com HTML/JS executava código no visualizador (XSS armazenado).
- A consulta ia quase crua ao FTS5: termos com `-`, `:`, `(` ou palavras como `AND` geravam erro.
- O resultado da busca não abria a conversa no ponto da mensagem.
- Legendas de mídia, transcrições de áudio e nomes de documentos não eram pesquisáveis.
- Mensagens próprias apareciam como "Desconhecido" nos resultados.

## Mudanças

- `repository.build_match_query`: cada termo é citado; palavras viram prefixo, `"aspas"` é frase exata, `-termo` exclui. A busca textual vale só para o corpo; o filtro de remetente usa `sender_name`.
- `repository.search`: snippet com marcadores de controle, escapado no servidor e só então convertido em `<mark>`. Filtros `sender`, `since`/`until` (ms), `order` (`relevance`, `recent`, `oldest`) e `offset`.
- `repository.messages_around` + `GET /api/chats/{id}/messages/around`: janela de mensagens centrada no resultado; `messages(..., after=)` pagina para mensagens mais novas.
- `indexer`: indexa texto, legenda, transcrição e nome de documento (tipo 9), detectando as colunas existentes em `message_media`. `INDEX_VERSION = 2`: índices antigos são recriados automaticamente.
- Interface: botão ⌕ na barra lateral (além de `/`), filtros de remetente, período, ordem e escopo; clique abre a mensagem destacada com "anteriores" e "mais recentes".
- Testes em `tests/test_search.py` com um `msgstore` sintético.

## Limitação

A indexação é incremental por `_id`. Uma transcrição criada depois que a mensagem já foi indexada só entra com `build-index.ps1 --reset`.
