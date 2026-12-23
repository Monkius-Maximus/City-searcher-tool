# Biblioteca de conhecimento offline — investigação

> Pergunta: dá para baixar a Wikipedia inteira e usar como "biblioteca offline" para o pesquisador rodar *in loco*, e talvez para chatbots dentro do jogo?
>
> Resposta curta: **dá, e o ecossistema já existe.** Mas a ideia tem duas metades com fontes, tamanhos e licenças diferentes. O pesquisador precisa do **Wikidata**, não da Wikipedia. A Wikipedia serve à interpretação e a um eventual chatbot, e tem uma licença que pesa num jogo comercial.

Investigado em dezembro de 2026. Os números de tamanho mudam a cada exportação e vieram de fontes secundárias, porque o diretório oficial (`download.kiwix.org`) estava bloqueado na sessão em que isto foi escrito. Confira na fonte antes de baixar.

---

## 1. As peças e quanto pesam

| Peça | O que é | Tamanho aproximado | Licença |
|---|---|---|---|
| Wikipedia em inglês, `maxi` | ZIM do Kiwix com texto e imagens | ~119 GiB (edição de ago/2026) | CC BY-SA 4.0 |
| Wikipedia em inglês, `nopic` | sem imagens | ~50 GB | CC BY-SA 4.0 |
| Wikipedia, `mini` | só introdução e infobox de cada artigo | ~95% menor que a completa | CC BY-SA 4.0 |
| Wikipedia em português | as mesmas três variantes | **não confirmado**: bem menor que a inglesa | CC BY-SA 4.0 |
| Wikidata, dump completo | todos os itens, em JSON | ~156 GB comprimido, ~1,5–1,8 TB descomprimido | **CC0** |
| Modelo de linguagem local | pesos de um modelo aberto (1B–8B parâmetros) | de ~1 a ~8 GB | varia por modelo |

O arquivo ZIM é o formato do [Kiwix](https://en.wikipedia.org/wiki/Kiwix): um arquivo só, com busca de texto completo, que abre sem internet. É o que os vídeos de "biblioteca do fim do mundo" usam.

---

## 2. A distinção que importa para este projeto

O `tools/research.py` tem duas camadas, e cada uma precisa de uma coisa diferente.

### Camada de estrutura → Wikidata

A árvore oficial de divisões e as cidades vêm de **dados estruturados**: a relação "contém a divisão" (P150), códigos ISO, população, coordenadas. Isso é Wikidata, não texto de artigo.

Três consequências:

- **O dump inteiro é grande demais e desnecessário.** O pesquisador usa uma fração mínima: divisões administrativas e cidades de um país. Um recorte por país, extraído uma vez do dump, deve ficar em dezenas de megabytes. Ainda não medi isso; é uma estimativa. Existem ferramentas abertas que filtram o dump por tipo de item.
- **O caminho mais barato já funciona hoje.** Cada resposta do Wikidata fica em `research/<país>/cache/`. Depois de rodar uma vez com rede, `--offline` refaz a pesquisa sem rede, inclusive em outra máquina se a pasta de cache for copiada junto.
- **A licença é a melhor possível.** O Wikidata é [CC0](https://www.wikidata.org/wiki/Wikidata:Licensing), ou seja, domínio público. Dá para embutir no jogo, vender, modificar, sem atribuição.

### Camada de interpretação → Wikipedia + modelo de linguagem

Decidir o grão cultural (este lugar reutiliza o arquétipo do sertão, ou precisa de um novo?) e escrever dossiês exige **conhecimento em texto**. Aqui a Wikipedia ajuda de verdade, de dois jeitos:

- **Como contexto para o modelo**, mesmo online. Hoje o `--interpret` manda à Claude só nome, hierarquia e população de cada unidade. Ela responde pelo que já sabe. Se cada unidade levar junto o resumo do seu artigo na Wikipedia, o modelo passa a justificar a escolha com base no texto, e alucina menos. O nome disso é RAG: recuperar o trecho certo e colocá-lo no pedido.
- **Como base para um modelo local**, totalmente offline. É a arquitetura que vários projetos abertos já montam: ZIM lido com `python-libzim`, modelo rodando no Ollama, e um orquestrador que busca os artigos e obriga o modelo a citá-los.

O custo honesto: **modelos locais pequenos são bem mais fracos nesse tipo de julgamento.** E é justamente o passo em que o playbook pede mais cuidado: o portão de dignidade, que proíbe enquadramento colonial e religião tratada como espetáculo. Um modelo local serve para rascunho. A revisão humana continua obrigatória, e mais importante do que com a Claude.

---

## 3. Licença: o ponto que pode travar o uso no jogo

| Fonte | Pode entrar no jogo comercial? | Obrigação |
|---|---|---|
| Wikidata | sim | nenhuma (CC0) |
| Texto da Wikipedia | sim | **atribuição** aos autores e **compartilhar igual** o texto derivado |
| Fatos tirados da Wikipedia | sim | fatos não têm direito autoral; o texto em si tem |

Na prática: **usar a Wikipedia para pesquisar e depois escrever o seu próprio texto** (como os dossiês já são escritos) não herda a licença. **Copiar ou parafrasear de perto** trechos da Wikipedia para dentro do jogo herda a CC BY-SA 4.0. Isso obriga a creditar os autores e a liberar aquele texto derivado sob a mesma licença.

Isso não é orientação jurídica. Antes de embarcar texto derivado da Wikipedia num produto, vale uma consulta.

---

## 4. Chatbots dentro do jogo

A ideia funciona tecnicamente: um NPC que responde sobre a cidade usando RAG. Mas distribuir a Wikipedia junto com o jogo tem quatro problemas:

1. **Tamanho.** Dezenas de GB a mais na instalação, para conteúdo que é 99% irrelevante ao jogo.
2. **Hardware.** O modelo local disputa a placa de vídeo com o próprio jogo. A faixa mais comum entre jogadores é de 8 GB de VRAM (veja a `lista-de-assets.md` §1).
3. **Alucinação com consequência.** Um NPC inventando fatos sobre a religião ou a história de uma comunidade real é exatamente o que o portão de dignidade existe para impedir.
4. **Licença.** Um NPC que cita a Wikipedia está distribuindo texto CC BY-SA.

**Recomendação:** o chatbot do jogo não deveria consultar a Wikipedia crua. Ele deveria consultar **o conhecimento curado do próprio projeto**: dossiês, arquétipos e o `world.json`. Esse material é:

- pequeno: kilobytes por cidade, não gigabytes;
- revisado: já passou pelos portões de modernidade e dignidade;
- seu: você escreveu, então não tem licença de terceiros;
- específico: fala de gameplay e lugar, não de tudo.

A Wikipedia entra **antes**, como fonte de pesquisa para escrever os dossiês. A biblioteca offline ajuda o pesquisador; o jogo carrega só o que foi curado.

---

## 5. Como isso se encaixa no que já existe

Do mais barato ao mais caro:

| Passo | O que muda | Esforço | Precisa baixar |
|---|---|---|---|
| **A. Cache como biblioteca** | nada: rodar online uma vez e copiar `research/<país>/cache/` | zero, já funciona | nada |
| **B. Contexto da Wikipedia no `--interpret`** | cada unidade leva o resumo do artigo; o modelo cita a fonte | pequeno | nada, se online; o ZIM do idioma, se offline |
| **C. Recorte do Wikidata por país** | uma nova fonte no `research.py` que responde as mesmas 4 consultas a partir de um arquivo local | médio | o dump uma vez (~156 GB), filtrado para MB |
| **D. Modelo local no `--interpret`** | adaptador para Ollama como alternativa à Claude | médio, com perda de qualidade | modelo (GBs) + ZIM |
| **E. NPC conversacional** | RAG sobre dossiês e `world.json`, não sobre a Wikipedia | grande, é design de jogo | nada da Wikipedia |

O `research.py` já foi escrito com a fonte separada da lógica. Toda consulta passa por um objeto com um método `sparql()`, e os testes usam uma fonte falsa no lugar do Wikidata. Os passos C e D são uma fonte nova e um interpretador novo, sem reescrever o resto.

**Minha recomendação:** fazer o B primeiro. Ele melhora a qualidade das sugestões de arquétipo já, com a Claude, e é a mesma peça que um modelo local vai precisar depois. O C e o D só se pagam se rodar sem internet for um requisito real e não uma conveniência.

---

## Fontes

- [Kiwix — Wikipedia](https://en.wikipedia.org/wiki/Kiwix)
- [Keeping all of Wikipedia offline for emergencies — Bibliome](https://psychosonicconsulting.com/guides/offline-wikipedia)
- [Offline Knowledge Library: Wikipedia to Go — Living Method](https://livingmethod.com/offline-knowledge-library-2026/)
- [How to Put Wikipedia on a USB Drive with Kiwix — Windows Forum](https://windowsforum.com/news/how-to-put-wikipedia-on-a-usb-drive-for-offline-use-in-windows-10-11-with-kiwix.449280/)
- [ZIM (file format) — Wikipedia](https://en.wikipedia.org/wiki/ZIM_(file_format))
- [Wikidata:Database download](https://www.wikidata.org/wiki/Wikidata:Database_download)
- [Wikidata subset build — track-your-regions, issue #1434](https://github.com/uncovering-world/track-your-regions/issues/1434)
- [wikidata-grep — filtro rápido para dumps do Wikidata](https://github.com/togatoga/wikidata-grep)
- [Wikidata:Licensing](https://www.wikidata.org/wiki/Wikidata:Licensing)
- [Creative Commons license — Wikipedia](https://en.wikipedia.org/wiki/Creative_Commons_license)
- [offline-wikipedia-llm — Kiwix + Ollama + RAG](https://github.com/ismael-joffroy-chandoutis/offline-wikipedia-llm)
- [offline-wikipedia-rag — python-libzim em vez de kiwix-serve (PR #1)](https://github.com/macromeer/offline-wikipedia-rag/pull/1)
- [kiwi-knowledge-system](https://github.com/Taariqmornings/kiwi-knowledge-system)
- [InfoForge: Offline Wikipedia as a RAG Source — Laser Lloyd](https://www.laserlloyd.com/projects/infoforge-offline-wikipedia-as-a-rag-source-for-my-local-ai-agents/)
