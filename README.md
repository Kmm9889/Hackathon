# IFNMG Face Access — Sistema Inteligente de Controle de Acesso

Protótipo desenvolvido para o **Hackathon SEINFO 2026 (IFNMG Campus Pirapora)** — desafio *"Solução para portaria do campus"*.

O sistema moderniza o controle de entrada e saída com reconhecimento facial local (`DeepFace`), regras por turno e modalidade de ensino, registro de atrasos, visitantes e veículos, conformidade LGPD e autorização de saída de alunos menores via **WhatsApp Cloud API (Meta)** — mantendo **sempre o porteiro no controle da decisão final**.

A interface foi unificada com a identidade visual do IFNMG (verde `#007a33` e vermelho `#cc1f2f`) no login, na portaria e no Django Admin. O acesso é feito por **e-mail institucional + senha**, com perfis de acesso (RBAC) e área “Meus dados” para alunos e servidores.

---

## Funcionalidades

### Fluxo principal preservado
`cadastro → câmera → liberar/negar → histórico`

1. **Cadastro de Pessoas e Biometria (Django Admin)**
   - Alunos (com vínculo de responsável para menores de 18 anos), servidores, terceirizados e visitantes.
   - **Foto obrigatória no cadastro**: o sistema só aceita uma imagem válida com **exatamente um rosto**. Fotos sem rosto, com mais de uma pessoa ou arquivos que não sejam imagem são recusados.
   - Geração automática do vetor facial (`encoding_facial`) ao salvar foto com consentimento LGPD válido (ou em lote via Admin / Painel Admin).
2. **Tela da Portaria (`/portaria/`)**
   - Câmera no navegador (`getUserMedia`) com captura manual ou leitura contínua (3s).
   - Identifica a pessoa e exibe foto, nome, tipo, curso/setor, turno, modalidade e status de autorização.
   - O porteiro decide **Liberar Acesso** ou **Negar Acesso**. Sem correspondência, exibe **“Rosto não reconhecido”**.
3. **Plano B Manual**
   - Busca instantânea por nome, matrícula/SIAPE ou documento quando o reconhecimento facial não ocorrer.
4. **Regras por Turno e Modalidade + Registro de Atrasos**
   - Avalia horários de entrada e saída por turno/modalidade (`Integrado`, `Subsequente`, `Superior`, `Comercial`, etc.).
   - Alerta o porteiro fora do horário permitido e marca automaticamente entradas em **atraso** no histórico.
5. **Saída de Aluno Menor via WhatsApp (Meta Cloud API)**
   - Porteiro registra solicitação de saída (status `Pendente`, expiração em 10 minutos).
   - Envia mensagem template com botões **“Autorizar”** e **“Negar”** ao responsável cadastrado.
   - Webhook `/webhook/whatsapp/` valida o número do responsável e atualiza o status.
   - Tela da portaria faz polling automático a cada 3 segundos e só desbloqueia a saída se `Autorizada`.
   - Em ambiente de demonstração (`WHATSAPP_ENABLED=False`), disponibiliza botões de simulação local do webhook.
6. **Avisos Automáticos aos Responsáveis**
   - Notifica o responsável de aluno menor em caso de **atraso na entrada** e de **saída do campus**.
7. **Visitantes e Veículos**
   - Registro rápido de visitantes (nome, documento, destino) e veículos (placa, modelo).
8. **Histórico, Filtros, Relatórios e Exportação CSV (`/historico/`)**
   - Filtros por pessoa/matrícula/placa, tipo, sentido, atraso e período.
   - Cards de resumo do relatório (total, entradas, saídas, atrasos e saídas pendentes).
   - Exportação CSV (UTF-8 com BOM) **exclusiva da Administração**.
   - Porteiros mantêm consulta read-only ao histórico para preservar o fluxo da portaria.
9. **LGPD e Perfis de Acesso (RBAC)**
   - Consentimento biométrico obrigatório (incluindo consentimento do responsável para menores).
   - Fotos servidas por rota autenticada (`/midia/pessoa/<id>/foto/`), encodings protegidos no servidor e auditoria em `LogConsultaBiometrica`.
   - Log de consultas a dados/fotos de outras pessoas, buscas manuais, reconhecimento facial, histórico e exportação.
   - Grupos padrão: **Administrador**, **Porteiro**, **Funcionario** e **Aluno**.

### Login, cadastro e perfis
- **Login único** em `/login/` para portaria e administração, com e-mail institucional e senha.
- `/admin/login/` redireciona para a mesma página unificada.
- **Cadastro** em `/cadastro/`: nome, e-mail institucional, matrícula/SIAPE opcional, senha e **foto do rosto obrigatória**.
  - Somente domínios definidos em `ALLOWED_EMAIL_DOMAINS` são aceitos.
  - A foto é validada no servidor: precisa ser uma imagem legível e conter **exatamente um rosto**. Se a `Pessoa` vinculada já tiver foto cadastrada, ela é mantida.
  - Todo novo cadastro nasce no perfil **Aluno**, sem `is_staff`/`is_superuser`.
  - O usuário é vinculado à `Pessoa` por matrícula ou e-mail já cadastrado.
- **Recuperação de senha** em `/recuperar-senha/` (em desenvolvimento o e-mail é impresso no console).
- **Meus dados** em `/meus-dados/`: aluno e funcionário/professor veem apenas o próprio histórico.
- **Painel & Perfis** em `/painel/` (Administração): cria/edita grupos e permissões, atribui perfis aos usuários e protege o último administrador ativo.
- **Redirecionamento após login**:
  - Administração → `/painel/`
  - Porteiro → `/portaria/`
  - Aluno e Funcionário/Professor → `/meus-dados/`

---

## Perfis de acesso

| Perfil | Acesso |
|---|---|
| **Aluno** | Apenas “Meus dados” e o próprio histórico. Nunca vê dados de outros alunos. |
| **Funcionário / Professor** | Apenas “Meus dados” e o próprio histórico. |
| **Porteiro** | Tela da portaria, busca manual, cadastro de visitantes/veículos, solicitação de saída e consulta read-only do histórico. Não exporta CSV. |
| **Administração (Diretor)** | Vê tudo de todos (alunos, servidores, professores, terceirizados e visitantes), histórico completo, atrasos, relatórios, exportação CSV, Django Admin e gestão de perfis. |

> O perfil **Administrador** é o que libera o painel de direção. Perfis personalizados criados no painel controlam permissões no Django Admin; para acesso à direção, marque o checkbox **Administração (direção)** no usuário.

---

## Instalação e Execução Local

### 1. Pré-requisitos
- Python 3.11+ (testado em Python 3.13 no Windows)
- Webcam (opcional — o sistema funciona normalmente com **Plano B Manual** caso não haja câmera)

### 2. Ambiente Virtual e Dependências
No diretório `Hackathon/`:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Variáveis de Ambiente
Copie `.env.example` para `.env` e ajuste conforme necessário:

```powershell
Copy-Item .env.example .env
```

Principais variáveis:
- `DATABASE_URL`: deixe vazio para usar **SQLite** (`db.sqlite3`) localmente, ou informe a string de conexão PostgreSQL do **Supabase**:
  `postgresql://postgres:SENHA@db.xxxx.supabase.co:5432/postgres?sslmode=require`
- `ALLOWED_EMAIL_DOMAINS`: domínios institucionais aceitos no cadastro. Padrão:
  `ifnmg.edu.br,aluno.ifnmg.edu.br`
- `EMAIL_BACKEND`: em desenvolvimento use `django.core.mail.backends.console.EmailBackend` para ver o link de recuperação no console.
- `FACE_MODEL_NAME`: modelo DeepFace (padrão `SFace`, leve para CPU; alternativas: `Facenet`, `ArcFace`).
- `WHATSAPP_ENABLED`: `False` para demo local com simulador ou `True` para Meta Cloud API real.
- `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`.
- `CSRF_TRUSTED_ORIGINS`: adicione a URL HTTPS do túnel (`ngrok` ou `cloudflared`) separada por vírgula.

### 4. Migrações e Dados de Demonstração (Seed)

```powershell
python manage.py migrate
python manage.py seed_demo
```

O comando `seed_demo` é idempotente e cria/verifica regras, pessoas, veículos, registros de exemplo e as contas abaixo.

### 5. Contas de demonstração

| Perfil | E-mail | Senha |
|---|---|---|
| Diretor (Administração) | `diretor@ifnmg.edu.br` | `diretor123` |
| Porteiro | `porteiro@ifnmg.edu.br` | `porteiro123` |
| Professor | `professor@ifnmg.edu.br` | `professor123` |
| Aluno 1 (Lucas) | `aluno1@aluno.ifnmg.edu.br` | `aluno123` |
| Aluno 2 (Ana) | `aluno2@aluno.ifnmg.edu.br` | `aluno123` |
| Legado (opcional) | `admin@ifnmg.edu.br` | `admin123` |

> As senhas são de demonstração. Em produção, troque-as e remova/ajuste o seed.

### 6. Executar o Servidor

```powershell
python manage.py runserver
```

Acesse:
- Login unificado: `http://127.0.0.1:8000/login/`
- Cadastro: `http://127.0.0.1:8000/cadastro/`
- Tela da Portaria: `http://127.0.0.1:8000/portaria/`
- Meus dados: `http://127.0.0.1:8000/meus-dados/`
- Histórico e CSV: `http://127.0.0.1:8000/historico/`
- Painel Administrativo: `http://127.0.0.1:8000/painel/`
- Django Admin: `http://127.0.0.1:8000/admin/` (redireciona o login para `/login/`)

### 7. Executar Testes Automatizados

```powershell
python manage.py test portaria -v 2
```

Os testes cobrem:
- cadastro com domínio inválido;
- cadastro válido criando perfil Aluno e vinculando Pessoa por matrícula;
- aluno A sem acesso aos dados/foto do aluno B (mesmo alterando a URL);
- professor vendo apenas os próprios dados;
- diretor vendo todos e exportando CSV;
- porteiro com histórico read-only e sem CSV;
- último administrador impedido de remover o próprio perfil;
- criação de perfil e atribuição a outro usuário;
- redirecionamento de login por perfil;
- login do admin redirecionando para a página unificada;
- renderização das telas principais com o design unificado;
- link de Administração na portaria apenas para administradores;
- link da Portaria no menu do Django Admin;
- auditoria LGPD ao visualizar foto, consultar histórico e exportar CSV;
- bloqueio de páginas e ações do Admin/painel para quem não é Administração (inclusive `is_staff=True` sem o perfil);
- senhas armazenadas com hash e validação por `check_password`;
- escaping de texto enviado pelo usuário nas telas;
- mensagem genérica em erro interno de API e no processamento facial, sem vazar detalhe técnico;
- neutralização de fórmulas maliciosas na exportação CSV.

---

## Como verificar manualmente os requisitos

### (1) Cadastro com e-mail de domínio inválido deve falhar
1. Acesse `/cadastro/`.
2. Tente cadastrar com `teste@gmail.com`.
3. O formulário deve exibir a mensagem de e-mail institucional permitido e **não** criar a conta.
4. Teste também com `teste@ifnmg.edu.br` ou `teste@aluno.ifnmg.edu.br` para confirmar que o cadastro funciona.

### (1.1) Foto de rosto obrigatória no cadastro
1. Acesse `/cadastro/` e tente concluir sem enviar foto. O sistema deve recusar com a mensagem de foto obrigatória.
2. Envie uma imagem sem rosto (por exemplo, uma paisagem). O sistema deve recusar informando que nenhum rosto foi detectado.
3. Envie uma foto com duas pessoas. O sistema deve recusar informando que há mais de um rosto.
4. Envie uma foto nítida com apenas um rosto. O cadastro deve concluir normalmente.
5. No Django Admin, tente cadastrar uma pessoa sem foto ou com imagem inválida. O formulário deve impedir o salvamento.

### (2) Aluno A não consegue ver dados do aluno B
1. Entre como `aluno1@aluno.ifnmg.edu.br` / `aluno123`.
2. Acesse `/meus-dados/`.
3. Confirme que só aparecem os registros do Aluno 1.
4. Tente forçar a URL com `?pessoa_id=<id do aluno 2>` — a página continua mostrando apenas os dados do Aluno 1.
5. Tente acessar diretamente `/midia/pessoa/<id do aluno 2>/foto/` — deve retornar **403**.
6. Confirme no Django Admin (`/admin/portaria/logconsultabiometrica/`) que consultas de terceiros geram log.

### (3) Diretor vê todos
1. Entre como `diretor@ifnmg.edu.br` / `diretor123`.
2. Acesse `/painel/` e `/historico/`.
3. Confirme que aparecem alunos, professor, terceirizado e visitante.
4. Use os filtros e clique em **Exportar CSV**.
5. Abra o CSV e confirme os registros de todos os tipos.

### (4) Diretor cria um perfil novo e atribui a outra pessoa
1. Entre como diretor e acesse `/painel/`.
2. Em **Criar ou atualizar perfil (grupo)**, informe `Coordenação de Curso`, marque as permissões desejadas e salve.
3. Em **Usuários e perfis de acesso**, localize o professor, marque o novo grupo e salve.
4. Confirme o badge do novo perfil na coluna “Perfis atuais”.
5. Para dar acesso de direção, marque **Administração (direção)** e salve.
6. Teste a proteção: com apenas um administrador ativo, tente desmarcar **Administração (direção)** do próprio usuário. O sistema deve bloquear com mensagem de erro.

### (5) O design é o mesmo no login, no admin e na portaria
1. Abra `/login/`, `/portaria/` e `/admin/`.
2. Confirme a logo do IFNMG, as cores verde/vermelho, a fonte e os botões no mesmo padrão.
3. No Admin, o menu lateral inclui **Portaria**; na Portaria, o menu superior inclui **Administração** apenas para quem tem permissão.
4. O título do Admin deve ser **“IFNMG Face Access – Administração”**.
5. O painel inicial do Admin deve exibir os números do dia: entradas, saídas, atrasos e saídas pendentes.

### (6) Verificações de segurança

1. Entre como aluno e tente abrir `/admin/`, `/admin/auth/user/` e `/painel/`. Todas devem retornar **403**; um usuário `is_staff=True` sem o grupo **Administrador** também deve ser bloqueado.
2. Tente enviar um POST para `/painel/` como aluno. A ação deve ser recusada com **403** e nenhum grupo deve ser criado.
3. Confira no banco (ou no Admin) que o campo `password` começa com um hash do Django (ex.: `pbkdf2_...`) e nunca com a senha digitada.
4. Cadastre uma pessoa com nome contendo `<script>alert(1)</script>` e abra `/meus-dados/` e `/painel/`. O texto deve aparecer escapado, sem executar script.
5. Force um erro interno de API (por exemplo, pare o serviço de reconhecimento facial) e confirme que a resposta é `{"ok": false, "erro": "Erro interno. Tente novamente."}`; o detalhe completo deve estar em `logs/ifnmg-face-access.log`.
6. Rode a auditoria de dependências com `python -m pip_audit` e confirme “No known vulnerabilities found”.

---

## Segurança e LGPD

- A filtragem é feita no **back-end**: `meus_dados` consulta `RegistroAcesso` por `pessoa__usuario=request.user`; parâmetros de URL não ampliam o escopo.
- Fotos são servidas por rota autenticada; o dono vê a própria foto e porteiros/administradores podem consultar fotos de terceiros, com registro em `LogConsultaBiometrica`.
- Consultas a pessoas, buscas manuais, reconhecimento facial, histórico, exportação CSV e alterações no Admin geram logs LGPD.
- O último administrador ativo não consegue remover o próprio perfil de administração pelo painel nem pelo Django Admin.
- Toda página e ação do Django Admin passa por `AdminAccessMiddleware`: além de `is_staff`, é obrigatório ter o perfil **Administrador** (ou ser superusuário ativo). Ações do painel `/painel/` também são protegidas no servidor pelo decorator `requer_perfil_administrador`, inclusive POSTs.
- Senhas são gravadas apenas com hash do Django (`create_user`/`set_password`); nenhuma senha é salva ou exibida em texto puro.
- Os templates usam autoescape do Django e o JavaScript da portaria monta a tela com `textContent`/`createElement`, sem `innerHTML` para dados vindos do usuário.
- Erros internos de API, falhas do WhatsApp e falhas no processamento facial retornam uma mensagem simples ao usuário; o detalhe técnico vai para `logs/ifnmg-face-access.log`.
- A exportação CSV neutraliza células que começam com `=`, `+`, `-` ou `@` para evitar injeção de fórmulas ao abrir no Excel/LibreOffice.
- Em produção, use HTTPS, `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY` forte e banco PostgreSQL.

### Auditoria de dependências

```powershell
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install pip-audit
.\venv\Scripts\python.exe -m pip_audit
```

A última auditoria executada não encontrou vulnerabilidades conhecidas após atualizar o `pip`. Rode o comando periodicamente e antes de publicar o sistema.

---

## Como Rodar o Webhook do WhatsApp na Demo (Túnel)

Para receber respostas reais de botões da **WhatsApp Cloud API (Meta)** rodando localmente:

### Opção A — Cloudflare Tunnel (gratuito, sem conta)
```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

### Opção B — ngrok
```powershell
ngrok http 8000
```

1. Copie a URL HTTPS gerada (ex.: `https://abc123.trycloudflare.com`).
2. Adicione no `.env`:
   ```env
   DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,abc123.trycloudflare.com
   CSRF_TRUSTED_ORIGINS=https://abc123.trycloudflare.com
   ```
3. No painel **Meta for Developers → WhatsApp → Configuration → Webhook**:
   - **Callback URL**: `https://abc123.trycloudflare.com/webhook/whatsapp/`
   - **Verify Token**: mesmo valor de `WHATSAPP_VERIFY_TOKEN` no `.env`
   - Assine o campo **`messages`**.
4. Cadastre no Meta WhatsApp Manager os templates aprovados:
   - `autorizacao_saida_menor` (pt_BR): corpo com 4 variáveis `{{1}}` responsável, `{{2}}` aluno, `{{3}}` motivo, `{{4}}` horário de expiração, e 2 botões de resposta rápida: **Autorizar** e **Negar**.
   - `aviso_movimentacao_aluno` (pt_BR): corpo com 4 variáveis `{{1}}` responsável, `{{2}}` aluno, `{{3}}` evento (`ATRASO NA ENTRADA` ou `SAÍDA DO CAMPUS`), `{{4}}` horário.

---

## Produção no Servidor do Campus

1. Configure `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY` forte e `DATABASE_URL` apontando para PostgreSQL.
2. Configure `ALLOWED_EMAIL_DOMAINS` com os domínios institucionais reais.
3. Execute `python manage.py collectstatic`.
4. Sirva atrás de HTTPS (Nginx/Caddy + Gunicorn/Waitress) — obrigatório para `getUserMedia` em rede local (exceto `localhost`) e para o webhook da Meta.
5. Ative `WHATSAPP_ENABLED=True` com número Business verificado e `WHATSAPP_APP_SECRET` preenchido para validação HMAC-SHA256 do webhook.
6. Troque as senhas de demonstração e revise os grupos/permissões antes de liberar o acesso.
