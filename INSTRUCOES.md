# Como fazer o deploy

## 1. Criar repo hospp-api no GitHub

Acesse: https://github.com/new
- Nome: hospp-api
- Visibilidade: Public (ou Private)
- NÃO inicialize com README

## 2. Push do código (execute este bat)

Clique duas vezes em `push-to-github.bat`

## 3. Deploy no Railway

1. Acesse https://railway.app → New Project → Deploy from GitHub
2. Selecione `Douglas-Tanaka/hospp-api`
3. Adicione variável de ambiente: HOSPP_DB_PATH = /caminho/para/hospp.db
4. Copie a URL pública gerada (ex: https://hospp-api.up.railway.app)

## 4. Configurar os Frontends no Vercel

No Vercel, para cada projeto (hospp-dashboard e zoho-dashboard):
- Settings → Environment Variables
- Adicione: VITE_API_URL = https://hospp-api.up.railway.app
- Redeploy

## 5. Testar localmente ANTES do Railway

Configure a variável HOSPP_DB_PATH e execute `start-local.bat`
Depois acesse http://localhost:8000/docs para ver todos os endpoints.
