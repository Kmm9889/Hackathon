# IFNMG Face Access — Sistema Inteligente de Controle de Acesso

Protótipo desenvolvido para o **Hackathon SEINFO 2026 (IFNMG Campus Pirapora)** — desafio *"Solução para portaria do campus"*.

O sistema moderniza o controle de entrada e saída com reconhecimento facial local (`DeepFace`), regras por turno e modalidade de ensino, registro de atrasos, visitantes e veículos, conformidade LGPD e autorização de saída de alunos menores via **WhatsApp Cloud API (Meta)** — mantendo **sempre o porteiro no controle da decisão final**.

---

## Funcionalidades do MVP

1. **Cadastro de Pessoas e Biometria (Django Admin)**:
   - Alunos (com vínculo de responsável para menores de 18 anos), servidores, terceirizados e visitantes.
   - Geração automática do vetor facial (`encoding_facial`) ao salvar foto com consentimento LGPD válido (ou em lote via ação do Admin / Painel Admin).
2. **Tela da Portaria (`/portaria/`)**:
   - Câmera no navegador (`getUserMedia`) com captura manual ou leitura contínua (3s).
   - Identifica a pessoa e exibe foto, nome, tipo, curso/setor, turno, modalidade e status de autorização.
   - O porteiro decide **Liberar Acesso** ou **Negar Acesso**. Sem correspondência, exibe **"Rosto não reconhecido"**.
3. **Plano B Manual**:
   - Busca instantânea por nome, matrícula/SIAPE ou documento quando o reconhecimento facial não ocorrer.
4. **Regras por Turno e Modalidade + Registro de Atrasos**:
   - Avalia horários de entrada e saída por turno/modalidade (`Integrado`, `Subsequente`, `Superior`, `Comercial`, etc.).
   - Alerta o porteiro fora do horário permitido e marca automaticamente entradas em **atraso** no histórico.
5. **Saída de Aluno Menor via WhatsApp (Meta Cloud API)**:
   - Porteiro registra solicitação de saída (status `Pendente`, expiração em 10 minutos).
   - Envia mensagem template com botões **"Autorizar"** e **"Negar"** ao responsável cadastrado.
   - Webhook `/webhook/whatsapp/` valida o número do responsável e atualiza o status.
   - Tela da portaria faz polling automático a cada 3 segundos e só desbloqueia a saída se `Autorizada`.
   - Em ambiente de demonstração (`WHATSAPP_ENABLED=False`), disponibiliza botões de simulação local do webhook.
6. **Avisos Automáticos aos Responsáveis**:
   - Notifica o responsável de aluno menor em caso de **atraso na entrada** e de **saída do campus**.
7. **Visitantes e Veículos**:
   - Registro rápido de visitantes (nome, documento, destino) e veículos (placa, modelo).
8. **Histórico, Filtros e Exportação CSV (`/historico/`)**:
   - Filtros por pessoa/matrícula/placa, tipo, sentido, atraso e período, com exportação em CSV (UTF-8 com BOM).
9. **LGPD e Perfis de Acesso (RBAC)**:
   - Consentimento biométrico obrigatório (incluindo consentimento do responsável para menores).
   - Fotos servidas por rota autenticada (`/midia/pessoa/<id>/foto/`), encodings protegidos no servidor e auditoria em `LogConsultaBiometrica`.
   - Grupos separados: **Administrador** e **Porteiro**.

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
- `FACE_MODEL_NAME`: modelo DeepFace (padrão `SFace`, leve para CPU; alternativas: `Facenet`, `ArcFace`).
- `WHATSAPP_ENABLED`: `False` para demo local com simulador ou `True` para Meta Cloud API real.
- `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`.
- `CSRF_TRUSTED_ORIGINS`: adicione a URL HTTPS do túnel (`ngrok` ou `cloudflared`) separada por vírgula.

### 4. Migrações e Dados de Demonstração (Seed)

```powershell
python manage.py migrate
python manage.py seed_demo
```

Contas criadas pelo `seed_demo`:
- **Porteiro**: `porteiro` / `porteiro123`
- **Administrador**: `admin` / `admin123`

### 5. Executar o Servidor

```powershell
python manage.py runserver
```

Acesse:
- Tela da Portaria: `http://127.0.0.1:8000/portaria/`
- Histórico e CSV: `http://127.0.0.1:8000/historico/`
- Painel Administrativo: `http://127.0.0.1:8000/painel/`
- Django Admin: `http://127.0.0.1:8000/admin/`

### 6. Executar Testes Automatizados

```powershell
python manage.py test
```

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
2. Execute `python manage.py collectstatic`.
3. Sirva atrás de HTTPS (Nginx/Caddy + Gunicorn/Waitress) — obrigatório para `getUserMedia` em rede local (exceto `localhost`) e para o webhook da Meta.
4. Ative `WHATSAPP_ENABLED=True` com número Business verificado e `WHATSAPP_APP_SECRET` preenchido para validação HMAC-SHA256 do webhook.
