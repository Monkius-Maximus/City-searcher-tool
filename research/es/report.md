# Pesquisa: España (ES)

Fonte: Wikidata (Q29). Consultas: 0 na rede, 7 do cache.

## Estrutura encontrada

| Nível | Nome sugerido | Unidades | Sem população | Sem coordenada |
|---|---|---|---|---|
| 0 | comunidad autónoma | 19 | 0 | 0 |
| 1 | provincia de España | 50 | 5 | 1 |
| 2 | municipio de España (cidades) | 67 | — | 0 |

## Confira os tipos de cada nível

Se um nível mistura tipos muito diferentes, a hierarquia do Wikidata para este país pode não ser a oficial — compare com o órgão de estatística (playbook, passo 0).

- **nível 0**: comunidad autónoma (16), nacionalidad histórica (4), región de España (2), ciudad autónoma de España (2), comunidad foral (1)
- **nível 1**: provincia de España (46), territorio histórico (3), provincia histórica de España (3), circunscripción electoral (2)

## Correções aplicadas (6)

De `corrections.json`, reaplicadas a cada pesquisa:

- **remove** plaza de soberanía (`Q191011`). No Wikidata as plazas de soberanía são 'territorio dependiente' e 'territorio disputado' sem código ISO, não uma comunidade autônoma.
- **remove** Murcia (`Q12225`). No Wikidata Murcia (Q12225) é só 'municipio de España' e a província é Q24271891 (ES-MU), então ela volta como cidade.
- **add** provincia de Cantabria (`Q31920747`). Cantabria é comunidade uniprovincial e o Wikidata tem a província como item próprio (Q31920747, 'provincia de España', ES-S), sem população declarada.
- **add** provincia de Navarra (`Q24004404`). Navarra é comunidade uniprovincial e o Wikidata tem a província como item próprio (Q24004404, 'provincia de España', ES-NA), sem população declarada.
- **add** La Rioja (`Q31844097`). La Rioja é comunidade uniprovincial e o Wikidata tem a província como item próprio (Q31844097, 'provincia de España'), mas sem código ISO, população nem coordenada.
- **add** provincia de Baleares (`Q107356469`). Baleares é comunidade uniprovincial e a província é o item Q107356469 (ES-PM), embora o Wikidata o marque só como 'provincia histórica' dissolvida em 1982.

## Cidades movidas para a única subdivisão (16)

Estavam ligadas a uma divisão que tem uma só subdivisão; foram para ela.

- Leganés: Comunidad de Madrid → Provincia de Madrid
- Cartagena: Región de Murcia → provincia de Murcia
- Móstoles: Comunidad de Madrid → Provincia de Madrid
- Alcobendas: Comunidad de Madrid → Provincia de Madrid
- Torrejón de Ardoz: Comunidad de Madrid → Provincia de Madrid
- Rivas-Vaciamadrid: Comunidad de Madrid → Provincia de Madrid
- Parla: Comunidad de Madrid → Provincia de Madrid
- Madrid: Comunidad de Madrid → Provincia de Madrid
- Pamplona: Navarra → provincia de Navarra
- Santander: Cantabria → provincia de Cantabria
- Alcorcón: Comunidad de Madrid → Provincia de Madrid
- Getafe: Comunidad de Madrid → Provincia de Madrid
- Palma de Mallorca: Islas Baleares → provincia de Baleares
- Logroño: La Rioja → La Rioja
- Fuenlabrada: Comunidad de Madrid → Provincia de Madrid
- Murcia: Región de Murcia → provincia de Murcia

## Pontos para revisar (0)

_nenhum ponto em aberto_

### Aceitos como estão (5)

- Ceuta (tipo): Ceuta é 'ciudad autónoma de España', divisão de primeiro nível sem províncias, então fica no nível 0 sem filhos.
- Ceuta (sem-filhos): Ceuta é 'ciudad autónoma de España', divisão de primeiro nível sem províncias, então fica no nível 0 sem filhos.
- Melilla (tipo): Melilla é 'ciudad autónoma de España', divisão de primeiro nível sem províncias, então fica no nível 0 sem filhos.
- Melilla (sem-filhos): Melilla é 'ciudad autónoma de España', divisão de primeiro nível sem províncias, então fica no nível 0 sem filhos.
- Navarra (tipo): Navarra é 'comunidad foral', que no Wikidata é subclasse de 'comunidad autónoma'.

## Maiores cidades encontradas

- Madrid — 3.506.730
- Barcelona — 1.717.247
- Valencia — 840.792
- Zaragoza — 702.435
- Sevilla — 689.423
- Málaga — 599.063
- Murcia — 486.453
- Palma de Mallorca — 434.786
- Las Palmas de Gran Canaria — 381.868
- Alicante — 366.221
- Bilbao — 351.124
- Córdoba — 323.262
- Valladolid — 302.614
- Vigo — 295.729
- Hospitalet de Llobregat — 289.510

## Próximos passos (playbook)

1. Revise este rascunho: níveis, nomes, cidades faltando ou sobrando.
2. Rode com `--interpret` para sugerir arquétipos (passos 2 e 5), ou declare `archetypeId` à mão nas unidades do grão cultural.
3. `python3 tools/research.py es --promote` e depois `python3 tools/worldbuild.py --country es`.
4. Abra `build/es/mapper.html`, ajuste as zonas e construa os mapas internos.
5. Lente do projeto (ex.: clubes da liga) e dossiês das cidades hero — passos 3, 4 e 6.
