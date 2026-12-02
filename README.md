# Sistema-de-Reserva-de-Ingressos

# 🎬 Cinema Booking

Sistema de reserva de ingressos para uma **rede de cinemas**, desenvolvido com foco em **engenharia de software**, utilizando **Monólito Modular**, **Clean Architecture** e boas práticas de desenvolvimento.

O projeto tem como objetivo simular um sistema real de venda de ingressos, permitindo que usuários visualizem filmes, escolham sessões, selecionem assentos e realizem reservas de forma segura, tratando concorrência e reservas temporárias.

---

## Objetivos

* Desenvolver um sistema com arquitetura escalável e de fácil manutenção.
* Aplicar conceitos de Engenharia de Software durante todo o ciclo de desenvolvimento.
* Estudar e aplicar boas práticas de modelagem de domínio.
* Implementar mecanismos de concorrência para evitar reservas duplicadas.
* Construir um projeto completo para portfólio.

---

## Principais Funcionalidades

### Usuários

* Cadastro
* Login
* Recuperação de senha
* Gerenciamento de perfil
* Histórico de reservas

### Cinemas

* Listagem de cinemas
* Visualização de detalhes
* Programação por cinema

### Filmes

* Listagem de filmes
* Pesquisa
* Detalhes
* Trailer
* Sinopse

### Sessões

* Listagem de sessões
* Filtro por cinema e data
* Visualização da disponibilidade dos assentos

### Reservas

* Seleção de assentos
* Reserva temporária
* Confirmação da reserva
* Cancelamento da reserva
* Expiração automática
* Liberação automática dos assentos

### Ingressos

* Geração automática após confirmação da reserva
* Visualização do ingresso
* QR Code para validação

### Administração

* Gerenciamento de usuários
* Gerenciamento de cinemas
* Gerenciamento de filmes
* Gerenciamento de sessões
* Gerenciamento de reservas

---

## Tecnologias

### Backend

* Python
* FastAPI
* SQLAlchemy
* PostgreSQL
* Alembic
* Pydantic
* JWT

### Frontend

* React
* TypeScript
* Vite
* Tailwind CSS

### Infraestrutura

* Docker
* Docker Compose
* GitHub Actions

---

## Arquitetura

O projeto será desenvolvido utilizando:

* Monólito Modular
* Clean Architecture
* SOLID
* Repository Pattern
* Dependency Injection

---

## Estrutura do Projeto

```text
cinema-booking/
│
├── backend/
├── frontend/
├── docs/
├── docker/
├── .github/
│   └── workflows/
├── docker-compose.yml
├── README.md
└── .gitignore
```

---

## Escopo do Projeto

O sistema representa uma **rede de cinemas**.

Algumas decisões de domínio adotadas:

* Catálogo de filmes compartilhado por toda a rede.
* Todas as salas utilizam o mesmo layout de assentos na primeira versão.
* Todos os assentos são do tipo comum.
* Reservas temporárias expiram automaticamente após 10 minutos.
* O ingresso é gerado automaticamente após a confirmação da reserva.
* O módulo de pagamentos será implementado em uma versão futura.

---

## Contratos da API

- `POST /api/v1/users` recebe `email` e retorna `202` com mensagem genérica. A pessoa define o nome e a senha em `POST /api/v1/users/confirm` com o código recebido por e-mail. A confirmação retorna `204` e o JWT é obtido pelo login. O cliente deve exibir a etapa de confirmação e encaminhar a pessoa para o login.
- `POST /api/v1/auth/password-reset/request` recebe `email` e retorna `202` com mensagem genérica. A confirmação em `POST /api/v1/auth/password-reset/confirm` recebe `token` e `new_password`, retornando `204` no sucesso. Os códigos expiram em 15 minutos e são consumidos uma vez. A rota autenticada `PUT /api/v1/users/change_password/{user_id}` exige `current_password` além dos campos já aceitos. Para contas anteriores à migração e após alteração administrativa do endereço, use `POST /api/v1/auth/email-verification/request` com a senha atual e `POST /api/v1/auth/email-verification/confirm` com o código para habilitar a recuperação. Quem já esqueceu a senha de uma conta legada sem endereço verificado precisa de atendimento assistido.
- `POST /api/v1/auth/login` mantém o JWT. Em uma janela de cinco minutos são admitidas 30 tentativas por IP e cinco por e-mail, com contadores em PostgreSQL. Uma tentativa acima do limite retorna `429` com `Retry-After` em segundos. A troca de senha e a solicitação autenticada de verificação de e-mail compartilham essa cota. Conta inexistente e senha incorreta retornam o mesmo `401`.
- Cada pedido aceita até cinco assentos. A mesma conta pode manter até cinco assentos vigentes por sessão. Pedidos grandes retornam `422` e excesso de cota retorna `409` sem gravar parte do lote. Reservas temporárias liberam cota após dez minutos.
- Novos layouts aceitam até 100 fileiras, 100 assentos por fileira e 2.000 assentos no total. O exemplo incluído na API tem 120 lugares. O teto de 2.000 acomoda uma margem para salas grandes e diferentes proporções. O repositório não contém um inventário de salas reais para confirmar a cobertura. Layouts de sessões legadas seguem legíveis, usando as dimensões registradas na sessão. Uma sala legada acima do teto precisa ajustar o layout antes de receber sessões novas.
- `GET /api/v1/sessions/{session_id}/seats` aceita `offset` posicional a partir de zero e `limit` entre 1 e 250, com padrão 250. A página percorre posições por fileira e assento e retorna em `available_seats` apenas os IDs disponíveis nessas posições. Repasse `next_offset` como texto no próximo `offset` para preservar precisão em mapas legados. Uma página sem assentos disponíveis ainda pode ter continuação. O cursor `null` indica o fim. Cada página reflete a disponibilidade no instante da consulta.

### Configuração do backend

Aplique as migrations com `uv run alembic upgrade head` a partir de `backend/`. Configure `SMTP_HOST`, `SMTP_PORT` e `SMTP_FROM_EMAIL` para entregar os códigos via SMTP com STARTTLS. Se necessário, configure também `SMTP_USERNAME` e `SMTP_PASSWORD`. A entrega ocorre em segundo plano no processo da API. Em caso de falha de envio ou reinício, a pessoa pode solicitar outro código. Há um intervalo de um minuto entre envios para o mesmo endereço e finalidade.

Em acesso direto, inicie o Uvicorn com `--no-proxy-headers`. Atrás de um proxy controlado, use `--proxy-headers --forwarded-allow-ips <IPs-ou-CIDRs-dos-proxies>` com a lista explícita de proxies confiáveis e configure o proxy para informar o IP observado. Use a mesma chave JWT em todas as instâncias para compartilhar os limites por conta e IP.

---

## Roadmap

* [x] Definição do escopo
* [x] Levantamento de requisitos
* [x] Modelagem do domínio
* [x] Casos de uso
* [ ] Modelo de domínio (DDD)
* [ ] Banco de dados
* [ ] API REST
* [ ] Estrutura do backend
* [ ] Estrutura do frontend
* [ ] Implementação
* [ ] Testes
* [ ] Docker
* [ ] CI/CD

---

## Objetivos de Aprendizado

Este projeto será utilizado para estudar e aplicar conceitos como:

* Estruturas de Dados
* Algoritmos
* Banco de Dados
* Backend
* Testes
* Design Patterns
* Clean Architecture
* Domain-Driven Design (DDD)
* Docker
* CI/CD
* Concorrência
* WebSockets
* Redis

---

## Licença

Este projeto foi desenvolvido para fins de estudo e portfólio.
