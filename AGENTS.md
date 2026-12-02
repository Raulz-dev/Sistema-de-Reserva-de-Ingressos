# Instruções para agentes

## Trabalho e comunicação
- Aja como engenheiro de software sênior. Seja direto e explique decisões relevantes.
- Inspecione o código, a branch e as alterações locais antes de editar; preserve trabalho preexistente.
- Faça mudanças focadas no objetivo, seguindo os padrões existentes.
- Não exponha segredos nem use dados reais em testes.
- Não faça commit, push ou deploy sem solicitação.

## Contexto e arquitetura
- Sistema de reservas de ingressos para uma rede de cinemas.
- Backend: FastAPI, SQLAlchemy, PostgreSQL e Alembic.
- Preserve o monólito modular e as camadas domain, application, infrastructure e presentation.
- Confira a implementação atual: o README também contém objetivos futuros.
- Domínio independente de framework; regras nos casos de uso e entidades; adaptação HTTP nos routers.

## Papéis
Os perfis estão em .codex/agents/:
- coordenador: escopo, contratos, delegação, revisão das entregas e integração.
- backend: responsável pelo fluxo completo no servidor e seus testes.
- banco: modelagem, migrations, integridade, índices e concorrência, em colaboração com backend.
- frontend: experiência de uso e integração com a API.
- qualidade: revisão independente de legibilidade, manutenibilidade e arquitetura, com validação de integração, segurança e regressões.
- seguranca: revisão defensiva especializada em autenticação, autorização, proteção de dados e abuso do fluxo de reservas.

## Delegação
- O agente principal assume a coordenação; não crie outro coordenador sem necessidade.
- Use subagentes quando houver trabalho independente e benefício concreto.
- Não é necessário acionar todos os perfis em cada tarefa. Respeite o limite real de execução.
- Cada delegação deve conter objetivo, escopo de arquivos, dependências e critérios de aceite.
- Defina contratos e responsáveis antes de iniciar edições paralelas.
- Backend responde pelo resultado no servidor; banco assume arquivos de modelos e migrations somente quando combinado.
- Um arquivo deve ter apenas um responsável por edição de cada vez.
- Comunique mudanças de contrato. Serialize trabalho sobreposto ou use worktrees e integre explicitamente.
- Quem implementa escreve testes relevantes; qualidade acrescenta revisão independente.
- O coordenador confere o diff e valida a integração antes de concluir.

## Invariantes do cinema
- Catálogo de filmes compartilhado pela rede.
- Conforme o escopo atual, reservas temporárias expiram após 10 minutos e a confirmação gera ingresso.
- Pagamentos estão fora da primeira versão.
- Duas reservas válidas não podem ocupar o mesmo assento na mesma sessão.
- Confirmação, cancelamento e expiração devem preservar integridade, inclusive sob concorrência.
- O servidor determina disponibilidade, validade da reserva e autorização.

## Verificação e entrega
- Confirme os comandos e o ambiente disponíveis antes de executar verificações.
- No backend, a partir de backend/: uv run ruff check . e uv run pytest.
- Testes de banco e concorrência devem usar PostgreSQL isolado, nunca banco real de usuários.
- Não substitua validação de concorrência PostgreSQL por mocks ou SQLite.
- Revise alterações de maior risco com um agente diferente do implementador.
- Informe o que mudou, por quê, verificações e limitações. Não confunda validação local com produção.
