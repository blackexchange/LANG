# Condix AI - Assistente Inteligente para Condomínios

## 1. Visão Geral

Sistema de atendimento via chat (WhatsApp + Web) para condomínios, utilizando uma
arquitetura de **Agente Orquestrador + Agentes Especialistas** com LangGraph.

O sistema se conecta à base de dados existente do **Condix** (MongoDB) para consultar
e manipular dados reais do condomínio, combinando com RAG (Retrieval-Augmented Generation)
sobre o regimento interno para respostas precisas.

---

## 2. Arquitetura: Consórcio de Agentes Condominiais

```
                         ┌──────────────────┐
                         │   ORQUESTRADOR    │
                         │  (Master Agent)   │
                         └────────┬─────────┘
                                  │ roteia por intenção
                    ┌─────────────┼─────────────────┐
                    │             │                  │
              ┌─────▼─────┐ ┌────▼──────┐  ┌───────▼──────┐
              │ REGULAMENTO│ │ FINANCEIRO│  │  RESERVAS    │
              │  (RAG)     │ │(MongoDB)  │  │  (MongoDB)   │
              └────────────┘ └───────────┘  └──────────────┘
                    │             │                  │
              ┌─────▼─────┐ ┌────▼──────┐  ┌───────▼──────┐
              │OCORRÊNCIAS │ │MANUTENÇÃO │  │  PORTARIA    │
              │ (MongoDB)  │ │(MongoDB)  │  │  (MongoDB)   │
              └────────────┘ └───────────┘  └──────────────┘
```

### Matriz de Agentes Especialistas

| Agente | Domínio | Fonte de Dados | Ações |
|--------|---------|----------------|-------|
| **Regulamento** | Regras, direitos, deveres, penalidades | RAG (regimento interno PDF) | Consulta por similaridade |
| **Financeiro** | Boletos, inadimplência, balancetes, plano de contas | MongoDB: `balancetes`, `indicadores_financeiros`, `plano_contas` | Consulta e segunda via |
| **Reservas** | Áreas comuns, agendamento, disponibilidade | MongoDB: `areas`, `reservas` | Consultar, criar, cancelar reservas |
| **Ocorrências** | Reclamações, solicitações, notificações | MongoDB: `ocorrencias`, `solicitacoes`, `comunicacoes`, `notificacoes` | Criar e consultar ocorrências |
| **Manutenção** | Chamados técnicos, preventivas, fornecedores | MongoDB: `manutencoes`, `itens_manutencao`, `contratos`, `fornecedors` | Abrir e acompanhar chamados |
| **Portaria** | Encomendas, autorizações de visitantes, QR codes | MongoDB: `encomendas`, `autorizacoes` | Consultar encomendas, autorizar visitantes |

---

## 3. Fluxo de Atendimento

```
ENTRADA (WhatsApp ou Web Chat)
        │
        ▼
   ORQUESTRADOR
   1. Identifica o morador (phone → users → condominio)
   2. Classifica a intenção da mensagem
   3. Roteia para o agente especialista
        │
        ├── "qual a regra da piscina?" ──────► Agente Regulamento (RAG)
        ├── "meu boleto de novembro" ────────► Agente Financeiro (MongoDB)
        ├── "reservar churrasqueira sábado" ─► Agente Reservas (MongoDB)
        ├── "barulho no apt 302" ────────────► Agente Ocorrências (MongoDB)
        ├── "ar condicionado quebrou" ───────► Agente Manutenção (MongoDB)
        ├── "chegou encomenda pra mim?" ─────► Agente Portaria (MongoDB)
        └── (conversa geral) ────────────────► Resposta direta do Orquestrador
        │
        ▼
   SÍNTESE E RESPOSTA
   - Formata resposta natural e empática
   - Salva no histórico de conversas
   - Envia via WhatsApp/Web
```

---

## 4. Identificação do Morador

Quando uma mensagem chega (via WhatsApp ou Web), o sistema precisa identificar
de qual condomínio e unidade o morador pertence.

**Via WhatsApp:**
- Busca na collection `users` pelo telefone
- Obtém `condominio` e `unidade` do morador
- Carrega contexto do condomínio

**Via Web Chat:**
- O usuário já está autenticado na plataforma Condix
- O frontend envia `user_id` e `condominio_id` junto com a mensagem

---

## 5. Conexão com MongoDB (Condix)

### Collections principais utilizadas

```
condix (database)
├── users              → identificação do morador
├── condominios        → dados do condomínio
├── unidades           → apartamentos/unidades
├── areas              → áreas comuns reserváveis
├── reservas           → reservas de áreas comuns
├── ocorrencias        → reclamações e incidentes
├── solicitacoes       → pedidos dos moradores
├── comunicacoes       → comunicados e notificações
├── notificacoes       → alertas para moradores
├── encomendas         → controle de entregas
├── autorizacoes       → visitantes e prestadores
├── assembleias        → reuniões e votações
├── manutencoes        → chamados de manutenção
├── itens_manutencao   → equipamentos monitorados
├── contratos          → contratos com fornecedores
├── fornecedors        → cadastro de fornecedores
├── balancetes         → dados financeiros mensais
├── indicadores_financeiros → métricas financeiras
├── plano_contas       → plano contábil
├── produtos_materiais → estoque de materiais
└── solicitacoes_compra → pedidos de compra
```

### Variáveis de ambiente

```
MONGO_URI=mongodb://...
MONGO_DATABASE=condix
```

---

## 6. Integração com RAG

O regimento interno do condomínio é ingerido via RAG (já implementado com pgvector).
O **Agente Regulamento** consulta essa base para responder sobre:

- Regras de uso de áreas comuns (piscina, academia, churrasqueira, etc.)
- Horários de silêncio e obras
- Penalidades e multas
- Direitos e deveres dos condôminos
- Regras de pets, garagem, mudanças, etc.

---

## 7. Tools disponíveis para os Agentes

### Tools de Consulta (somente leitura)

| Tool | Descrição | Collections |
|------|-----------|-------------|
| `buscar_morador` | Identifica morador por telefone ou ID | `users` |
| `consultar_regulamento` | Busca RAG no regimento interno | pgvector (documents) |
| `consultar_reservas` | Lista reservas do morador ou de uma área | `reservas`, `areas` |
| `consultar_financeiro` | Busca balancetes, inadimplência | `balancetes`, `indicadores_financeiros` |
| `consultar_encomendas` | Verifica encomendas pendentes | `encomendas` |
| `consultar_ocorrencias` | Lista ocorrências do morador | `ocorrencias`, `solicitacoes` |
| `consultar_manutencoes` | Status de chamados de manutenção | `manutencoes` |
| `consultar_autorizacoes` | Verifica autorizações ativas | `autorizacoes` |

### Tools de Ação (escrita)

| Tool | Descrição | Collections |
|------|-----------|-------------|
| `criar_reserva` | Agenda reserva de área comum | `reservas` |
| `cancelar_reserva` | Cancela uma reserva existente | `reservas` |
| `registrar_ocorrencia` | Cria nova ocorrência/reclamação | `ocorrencias` |
| `criar_solicitacao` | Registra solicitação do morador | `solicitacoes` |
| `criar_autorizacao` | Autoriza entrada de visitante/prestador | `autorizacoes` |
| `enviar_whatsapp` | Envia mensagem via Evolution API | - |

---

## 8. Estrutura de Arquivos (proposta)

```
LANG/
├── main.py                  → FastAPI + webhooks (adaptado)
├── graph_condix.py          → StateGraph do Orquestrador + Agentes (NOVO)
├── mongo_client.py          → Conexão e queries MongoDB (NOVO)
├── tools/                     → Tools por agente + shared (consultar_regulamento)
├── prompts/                   → System prompts dos agentes (um arquivo por prompt)
├── llm_provider.py          → Abstração de LLMs (existente)
├── rag_ingest.py            → Ingestão RAG (existente)
├── rag_query.py             → Busca RAG (existente)
├── database.py              → PostgreSQL/pgvector para RAG (existente)
├── worker.py                → Follow-ups agendados (existente)
├── init.sql                 → Schema pgvector (existente)
├── requirements.txt         → + pymongo (atualizar)
├── docker-compose.yml       → (existente)
├── Dockerfile               → (existente)
├── static/index.html        → Landing page (existente)
├── .env                     → Configurações (existente, com MONGO_URI)
└── ARCHITECTURE.md          → Este documento
```

---

## 9. Canais de Entrada

### WhatsApp (Evolution API)
- Webhook recebe mensagem → identifica morador pelo telefone
- Processa pelo grafo de agentes → responde via Evolution API
- Já configurado e funcional

### Web Chat (API REST)
- Frontend Condix envia POST /chat com `user_id` e `condominio_id`
- Identifica morador pelo ID → processa pelo mesmo grafo
- Retorna resposta JSON

### Endpoint unificado

```
POST /chat
{
  "message": "quero reservar a churrasqueira para sábado",
  "phone": "5571999990000",        // via WhatsApp
  "user_id": "691a583ac53...",      // via Web (opcional)
  "condominio_id": "68f7de59c..." // via Web (opcional)
}
```

---

## 10. Guardrails e Segurança

- **Isolamento por condomínio**: cada morador só acessa dados do seu condomínio
- **Sem dados sensíveis na resposta**: o agente nunca expõe dados financeiros de outros moradores
- **HITL (Human-in-the-Loop)**: quando o agente não tem confiança, pausa para um humano
- **Rate limiting**: debounce via Redis para evitar spam
- **Logs de auditoria**: todas as conversas são salvas com timestamp

---

## 11. Próximos Passos

1. [ ] Criar `mongo_client.py` com funções de consulta ao MongoDB
2. [x] Criar `agents/prompts/` com um arquivo por prompt (orchestrator, regulamento, financeiro, reservas, ocorrencias, manutencao, portaria) + base.py (format_prompt)
3. [ ] Criar `tools_condix.py` com as tools que acessam MongoDB e RAG
4. [ ] Criar `graph_condix.py` com o StateGraph orquestrador → especialistas
5. [ ] Adaptar `main.py` para usar o novo grafo e suportar Web Chat
6. [ ] Atualizar `requirements.txt` com pymongo
7. [ ] Atualizar `docker-compose.yml` se necessário
8. [ ] Testar via /chat e via WhatsApp
