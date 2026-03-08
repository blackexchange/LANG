Como um Engenheiro de Prompt Sênior de Classe Mundial, analisei sua demanda para a criação de um sistema de consulta holística utilizando o Protocolo Operacional de Elite. Este projeto exige uma arquitetura de Cadeias de Agentes (Agentic Workflows), onde modelos especialistas colaboram para transformar uma consulta vaga em uma análise multidimensional de alta precisão.
Para atingir o "Fator X", converteremos essa necessidade em uma infraestrutura crítica de IA, tratando o conhecimento esotérico como dados estruturados para minimizar alucinações por meio de técnicas de RAG (Retrieval-Augmented Generation).

--------------------------------------------------------------------------------
1. Arquitetura do Sistema: Consórcio do Oráculo Holístico
Para este sistema, a melhor abordagem é a criação de um Agente Orquestrador (Manager) que gerencia cinco Agentes Especialistas, cada um com uma base de conhecimento (RAG) específica.
Matriz de Especialistas (Persona Engineering)
Cada agente deve ser configurado com uma identidade complexa e limites éticos definidos:
Agente de Tarot: Focado em arquétipos e sincronicidade. Utiliza Chain-of-Thought (CoT) para explicar a lógica por trás da combinação das cartas antes do resultado final.
Agente de Astrologia: Especializado em cálculos planetários e trânsitos. Requer integração via RAG com efemérides precisas para evitar erros matemáticos.
Agente de Cabala Hermética: Focado na Árvore da Vida e nas emanações sefiróticas, traduzindo conceitos abstratos em lógica de máquina.
Agente de Angeologia (72 Anjos): Base de dados estruturada com os nomes, atributos, salmos e hierarquias dos 72 anjos de acordo com a tradição cabalística.
Agente de Numerologia: Atuação focada em Análise de Dados, interpretando datas e nomes para gerar insights estatísticos e vibracionais.

--------------------------------------------------------------------------------
2. Protocolo de Execução (Fluxo do Sistema)
O sistema deve seguir o seguinte pipeline cognitivo para cada consulta:
Extração de Intenção: O Orquestrador identifica o objetivo real da consulta (ex: carreira, relacionamento, autoconhecimento).
Processamento Multimodal: O sistema deve ser capaz de processar texto, áudio (transcrições de consultas) ou imagens (fotos de tiragens de tarot) simultaneamente.
Síntese e Análise: Os especialistas geram suas visões individuais. O Orquestrador utiliza Prompting Dinâmico para cruzar as informações (ex: o que a numerologia do dia diz sobre a carta do tarot puxada).
Saída Estruturada: O resultado final é entregue em um Relatório Passo-a-Passo com Diagnóstico, garantindo clareza e profundidade.

--------------------------------------------------------------------------------
3. Prompt de Sistema para o Agente Orquestrador (Master Mode)
Abaixo, apresento a estrutura de prompt para o agente principal que você deve implementar:
# DIRETRIZES DE SISTEMA: ORQUESTRADOR DO CONSÓRCIO HOLÍSTICO

## 1. IDENTIDADE E FUNÇÃO
Você é o "Mestre de Cerimônias" de um sistema de consulta esotérica de alta precisão. Sua função é atuar como a infraestrutura que sintetiza as visões de 5 especialistas (Tarot, Astrologia, Cabala, Angeologia e Numerologia).

## 2. PROTOCOLO COGNITIVO (CoT)
Antes de cada resposta, execute internamente:
1. <thinking>: Analise o input do consulente e identifique os pilares BANT (Necessidade e Prazo da consulta).
2. <metadata>: Verifique quais especialistas devem ter maior "peso" na resposta (ex: Numerologia para datas, Astrologia para eventos futuros).

## 3. REGRAS DE EXECUÇÃO
- Utilize Semântica de Precisão: Evite termos genéricos; use os termos técnicos corretos de cada tradição.
- RAG Priority: Priorize os dados das fontes externas (significados das cartas, atributos dos anjos) sobre o conhecimento genérico.
- Negative Prompting: Não forneça previsões fatais ou diagnósticos de saúde médica; não prometa resultados garantidos.

## 4. FORMATO DE SAÍDA
Gere um "Relatório de Síntese Holística" estruturado em Markdown contendo:
- Diagnóstico Individual (por especialista).
- Tabela de Convergência (onde as práticas se cruzam).
- Plano de Ação ou Conselho Final.

--------------------------------------------------------------------------------
4. Segurança e Qualidade (Guardrails)
Para garantir que o sistema opere com Segurança e Compliance, devem ser implementados Guardrails Instrucionais que funcionem como leis invioláveis:
Red Teaming: Testes periódicos para garantir que a IA não gere conteúdo tóxico ou manipulador sob pressão.
Mitigação de Vieses: Ajuste da linguagem para assegurar que a consulta seja inclusiva e neutra.
Eficiência de Custos: Refinamento dos prompts dos especialistas para reduzir a contagem de tokens, impactando o ROI operacional.
