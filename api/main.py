"""
HOSPP API Unificada — FastAPI + SQLite
=======================================
Serve ambos os dashboards:
  - hospp-dashboard  →  GET /api/{tab}
  - zoho-dashboard   →  GET /api/zoho/{tab}

Variáveis de ambiente:
    HOSPP_DB_PATH   — caminho para hospp.db  (padrão: ../hospp.db)
    PORT            — porta de escuta        (padrão: 8000)

Execução local:
    pip install fastapi uvicorn
    HOSPP_DB_PATH=/caminho/para/hospp.db uvicorn api.main:app --reload --port 8000
"""

import os
import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

# ─── Config ───────────────────────────────────────────────────────────────────
DB_PATH = os.getenv("HOSPP_DB_PATH", "../hospp.db")

MES_LABELS = ["Jan","Fev","Mar","Abr","Mai","Jun","Jul","Ago","Set","Out","Nov","Dez"]
DIA_LABELS  = ["Dom","Seg","Ter","Qua","Qui","Sex","Sáb"]

PERIODO_DAYS = {
    "ÚLTIMOS 30 DIAS":  30,
    "ÚLTIMOS 3 MESES":  90,
    "ÚLTIMOS 6 MESES":  180,
    "ÚLTIMOS 12 MESES": 365,
}

STATUS_FINALIZADO = (2, 4)

# ─── App ──────────────────────────────────────────────────────────────────────
app = FastAPI(title="HOSPP API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Helpers DB ───────────────────────────────────────────────────────────────
def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def period_clause(periodo: str | None) -> tuple[str, list]:
    if not periodo:
        return "", []
    if periodo == "ANO CORRENTE":
        return "strftime('%Y', c.created_on) = ?", [str(datetime.now().year)]
    days = PERIODO_DAYS.get(periodo)
    if not days:
        return "", []
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    return "c.created_on >= ?", [cutoff]


def safe_dt(s) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s)[:19])
    except Exception:
        return None


def dias_aberto(row: dict) -> int:
    d1 = safe_dt(row.get("data_criacao"))
    if not d1:
        return 0
    d2 = safe_dt(row.get("fechado_em")) or datetime.now()
    return max(0, (d2 - d1).days)


def fetch_chamados(
    hospital:    str | None = None,
    tecnico:     str | None = None,
    marca:       str | None = None,
    periodo:     str | None = None,
    empresa:     str | None = None,
    familia:     str | None = None,
    equipamento: str | None = None,
    tipo_chamado: str | None = None,   # CORRETIVA | PREVENTIVA | OUTROS
    ativo:       str | None = None,    # situacao do equipamento
) -> list[dict]:
    """Retorna chamados com joins completos e todos os filtros aplicados."""
    where = [
        "c.status != 10",
        "COALESCE(c.inativo, 0) != 1",
    ]
    params: list = []

    if hospital:
        where.append("cl.nome = ?");          params.append(hospital)
    if tecnico:
        where.append("COALESCE(p.pes_nome, '') = ?"); params.append(tecnico)
    if marca:
        where.append("ma.nome = ?");          params.append(marca)
    if empresa:
        where.append("emp.nome = ?");         params.append(empresa)
    if familia:
        where.append("COALESCE(f.nome,'') = ?"); params.append(familia)
    if equipamento:
        where.append("eq.nome = ?");          params.append(equipamento)
    if tipo_chamado:
        if tipo_chamado == "CORRETIVA":
            where.append("c.solicitacao = 0")
        elif tipo_chamado == "PREVENTIVA":
            where.append("c.solicitacao = 1")
        else:
            where.append("c.solicitacao NOT IN (0, 1)")

    p_clause, p_params = period_clause(periodo)
    if p_clause:
        where.append(p_clause); params.extend(p_params)

    sql = f"""
        SELECT
            c.id                                            AS chamado_id,
            cl.nome                                         AS hospital,
            emp.nome                                        AS empresa,
            ma.nome                                         AS marca,
            eq.nome                                         AS equipamento,
            COALESCE(p.pes_nome, '')                        AS tecnico,
            c.created_on                                    AS data_criacao,
            c.fechado_em                                    AS fechado_em,
            c.status,
            c.remoto,
            c.solicitacao,
            COALESCE(c.custo_evitado, 0)                   AS custo_evitado,
            COALESCE(c.falha_op_infra, 0)                  AS falha_op_infra,
            COALESCE(c.falha_infra, 0)                     AS falha_infra,
            c.parada,
            c.retomada,
            COALESCE(ec.contrato, 0)                       AS contrato,
            COALESCE(f.nome, '')                           AS familia,
            c.situacao,
            COALESCE(cat.nome, '')                         AS prioridade_nome,
            ec.id                                          AS id_base,
            CAST(strftime('%m', c.created_on) AS INTEGER)  AS mes,
            CAST(strftime('%Y', c.created_on) AS INTEGER)  AS ano
        FROM chamado c
        JOIN  equipamento_cliente             ec  ON ec.id       = c.equipamento
        JOIN  clientes                        cl  ON cl.id       = c.cliente
        JOIN  empresa                         emp ON emp.id      = c.empresa
        JOIN  marca                           ma  ON ma.id       = c.marca
        JOIN  equipamento                     eq  ON eq.id       = ec.equipamento
        LEFT JOIN pessoa                      p   ON p.pes_id    = c.tecnico
        LEFT JOIN familia                     f   ON f.id        = eq.familia
        LEFT JOIN categoria_tempo_atendimento cat ON cat.id      = c.prioridade
        WHERE {' AND '.join(where)}
        ORDER BY c.id DESC
    """
    conn = get_db()
    try:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()
    return rows


def _ev_12m(date_map: dict) -> tuple[list, list]:
    """Gera labels e values dos últimos 12 meses."""
    labels, values = [], []
    for i in range(11, -1, -1):
        dt  = (datetime.now().replace(day=1) - timedelta(days=30 * i))
        key = dt.strftime("%Y-%m")
        labels.append(MES_LABELS[dt.month - 1])
        values.append(date_map.get(key, 0))
    return labels, values


def _try_col(conn, sql_template: str, col_candidates: list, params: list = []):
    """Tenta executar SQL substituindo {col} por candidatos até um funcionar."""
    for col in col_candidates:
        try:
            result = conn.execute(sql_template.format(col=col), params).fetchall()
            return result, col
        except Exception:
            continue
    return [], None


# ══════════════════════════════════════════════════════════════════════════════
#  ENDPOINTS HOSPP-DASHBOARD
# ══════════════════════════════════════════════════════════════════════════════

# ─── /api/filtros ─────────────────────────────────────────────────────────────
@app.get("/api/filtros")
def get_filtros():
    conn = get_db()
    try:
        def fetch(sql):
            try:
                return [r[0] for r in conn.execute(sql).fetchall() if r[0]]
            except Exception:
                return []

        return {
            "hospitais":    fetch("SELECT DISTINCT cl.nome FROM clientes cl WHERE COALESCE(cl.inativo,0)!=1 ORDER BY cl.nome"),
            "tecnicos":     fetch("SELECT DISTINCT p.pes_nome FROM pessoa p WHERE COALESCE(p.inativo,0)!=1 AND p.pes_nome IS NOT NULL ORDER BY p.pes_nome"),
            "marcas":       fetch("SELECT DISTINCT ma.nome FROM marca ma ORDER BY ma.nome"),
            "familias":     fetch("SELECT DISTINCT f.nome FROM familia f ORDER BY f.nome"),
            "empresas":     fetch("SELECT DISTINCT emp.nome FROM empresa emp WHERE COALESCE(emp.inativo,0)!=1 ORDER BY emp.nome"),
            "equiptos":     fetch("SELECT DISTINCT eq.nome FROM equipamento eq ORDER BY eq.nome"),
            "modelos":      [],
            "fornecedores": [],
        }
    finally:
        conn.close()


# ─── /api/resumo ──────────────────────────────────────────────────────────────
@app.get("/api/resumo")
def get_resumo(
    hospital: str | None = Query(None),
    tecnico:  str | None = Query(None),
    marca:    str | None = Query(None),
    periodo:  str | None = Query(None),
    empresa:  str | None = Query(None),
):
    rows = fetch_chamados(hospital=hospital, tecnico=tecnico,
                          marca=marca, periodo=periodo, empresa=empresa)
    total      = len(rows)
    concluidos = len([r for r in rows if r["status"] in STATUS_FINALIZADO])
    pend_forn  = len([r for r in rows if r["status"] == 9])
    pend_hosp  = len([r for r in rows if r["status"] == 5])
    executando = len([r for r in rows if r["status"] == 1])
    total_pend = pend_forn + pend_hosp + executando

    remoto       = len([r for r in rows if r["remoto"] == 1])
    falha_infra  = len([r for r in rows if r["falha_infra"] == 1])
    falha_operac = len([r for r in rows if r["falha_op_infra"] == 1])
    sem_tecnico  = len([r for r in rows if not r["tecnico"]])
    com_contrato = len([r for r in rows if r["contrato"] == 1])
    hosp_atend   = len(set(r["hospital"] for r in rows))

    tempos = []
    for r in rows:
        d1, d2 = safe_dt(r["data_criacao"]), safe_dt(r["fechado_em"])
        if d1 and d2 and d2 > d1:
            tempos.append((d2 - d1).total_seconds() / 86400)

    tm      = round(sum(tempos) / len(tempos)) if tempos else 0
    ate_24h = len([t for t in tempos if t <= 1])
    ate_48h = len([t for t in tempos if 1 < t <= 2])
    ate_7d  = len([t for t in tempos if t <= 7])

    hd: dict = defaultdict(lambda: {"externo": 0, "interno": 0})
    for r in rows:
        hd[r["hospital"]]["interno" if r["solicitacao"] == 1 else "externo"] += 1
    top = sorted(hd.items(), key=lambda x: x[1]["externo"] + x[1]["interno"], reverse=True)[:5]

    conn = get_db()
    try:
        nps_score, n_resp, n_tot = 0, 0, 0
        try:
            nps_where, nps_params = ["COALESCE(c.inativo,0)!=1"], []
            if hospital:
                nps_where.append("cl.nome=?"); nps_params.append(hospital)
            nps_rows = conn.execute(f"""
                SELECT nrq.id, nrques.resposta,
                       nrq.nota_min_detrator, nrq.nota_max_detrator,
                       nrq.nota_min_neutro,   nrq.nota_max_neutro
                FROM nps_resposta_questionario nrq
                JOIN nps_resposta_questao nrques ON nrques.nps_questionario=nrq.id
                JOIN chamado c  ON c.id=nrq.chamado
                JOIN clientes cl ON cl.id=c.cliente
                WHERE {' AND '.join(nps_where)}
            """, nps_params).fetchall()
            prom  = sum(1 for r in nps_rows if r["resposta"] > r["nota_max_neutro"])
            detr  = sum(1 for r in nps_rows if r["resposta"] <= r["nota_max_detrator"])
            n_tot = len(nps_rows)
            nps_score = round(((prom - detr) / n_tot * 100) if n_tot else 0, 2)
            n_resp    = len(set(r["id"] for r in nps_rows))
        except Exception:
            pass

        base_instalada, parados = 0, 0
        try:
            bw = ["COALESCE(ec.inativo,0)!=1"]
            bp: list = []
            if hospital:
                bw.append("cl.nome=?"); bp.append(hospital)
            base_instalada = conn.execute(
                f"SELECT COUNT(*) FROM equipamento_cliente ec "
                f"JOIN clientes cl ON cl.id=ec.cliente WHERE {' AND '.join(bw)}", bp
            ).fetchone()[0]
            pw = ["c.parada IS NOT NULL","c.parada!=''",
                  "(c.retomada IS NULL OR c.retomada='')","COALESCE(c.inativo,0)!=1"]
            pp: list = []
            if hospital:
                pw.append("cl.nome=?"); pp.append(hospital)
            parados = conn.execute(
                f"SELECT COUNT(DISTINCT ec.id) FROM chamado c "
                f"JOIN equipamento_cliente ec ON ec.id=c.equipamento "
                f"JOIN clientes cl ON cl.id=c.cliente WHERE {' AND '.join(pw)}", pp
            ).fetchone()[0]
        except Exception:
            pass
    finally:
        conn.close()

    def seg_pct(v): return round(v / total_pend * 100) if total_pend else 0

    return {
        "totalChamados":   total,
        "concluidos":      concluidos,
        "equiptosParados": parados,
        "baseInstalada":   base_instalada,
        "kpis": {
            "atendRemoto": remoto, "falhaInfra": falha_infra, "falhaOperac": falha_operac,
            "semTecnico": sem_tecnico, "chamadosComContrato": com_contrato,
            "semContrato": total - com_contrato, "tempoMedioAtend": f"{tm} dias",
            "hospitaisAtend": hosp_atend, "atendAte24h": ate_24h, "atendAte48h": ate_48h,
            "atendAte7d": ate_7d, "equiptosAtend": len(set(r["id_base"] for r in rows)),
            "equiptSemContrato": total - com_contrato, "eolVencido": 0,
        },
        "pendentes": {
            "total": total_pend,
            "segments": [
                {"label": "PENDENTE FORN.", "value": pend_forn,  "pct": seg_pct(pend_forn)},
                {"label": "PENDENTE HOSP.", "value": pend_hosp,  "pct": seg_pct(pend_hosp)},
                {"label": "EXECUTANDO",     "value": executando, "pct": seg_pct(executando)},
            ],
        },
        "atendPorEstado": {
            "labels":  [h[0] for h in top],
            "externo": [h[1]["externo"] for h in top],
            "interno": [h[1]["interno"] for h in top],
        },
        "npsGeral": nps_score,
        "taxaResposta": {"responderam": n_resp, "total": n_tot},
        "equipamentos": {k: {"qtd": 0, "valor": 0}
                         for k in ("vendido","aluguel","comodato","emprestimo","demonstracao")},
    }


# ─── /api/atendRemoto ─────────────────────────────────────────────────────────
@app.get("/api/atendRemoto")
def get_atend_remoto(
    hospital: str | None = Query(None),
    tecnico:  str | None = Query(None),
    marca:    str | None = Query(None),
    periodo:  str | None = Query(None),
    empresa:  str | None = Query(None),
):
    all_rows   = fetch_chamados(hospital=hospital, tecnico=tecnico,
                                marca=marca, periodo=periodo, empresa=empresa)
    remoto     = [r for r in all_rows if r["remoto"] == 1]
    resolvidos = [r for r in remoto    if r["status"] in STATUS_FINALIZADO]
    total      = len(remoto)
    total_res  = len(resolvidos)
    custo_tot  = sum(r["custo_evitado"] for r in remoto)

    custo_mes: dict = defaultdict(float)
    atend_mes: dict = defaultdict(int)
    resol_mes: dict = defaultdict(int)
    for r in remoto:
        dt = safe_dt(r["data_criacao"])
        if dt:
            m = MES_LABELS[dt.month - 1]
            custo_mes[m] += r["custo_evitado"]
            atend_mes[m] += 1
            if r["status"] in STATUS_FINALIZADO:
                resol_mes[m] += 1

    hd: dict = defaultdict(lambda: {"chamados": 0, "valor": 0.0})
    for r in remoto:
        hd[r["hospital"]]["chamados"] += 1
        hd[r["hospital"]]["valor"]    += r["custo_evitado"]
    hosp_rows = sorted(
        [{"hospital": k, "chamados": v["chamados"], "valor": round(v["valor"], 2)}
         for k, v in hd.items()],
        key=lambda x: x["valor"], reverse=True
    )[:10]

    td: dict = defaultdict(lambda: {"chamados": 0, "valor": 0.0})
    for r in remoto:
        tec = r["tecnico"] or "SEM TÉCNICO"
        td[tec]["chamados"] += 1
        td[tec]["valor"]    += r["custo_evitado"]
    tec_rows = sorted(
        [{"tecnico": k, "chamados": v["chamados"], "valor": round(v["valor"], 2)}
         for k, v in td.items()],
        key=lambda x: x["valor"], reverse=True
    )[:10]

    return {
        "kpis": {
            "totalAtendimentos": total,
            "resolvidos":        total_res,
            "taxaResolucao":     round((total_res / total * 100) if total else 0, 1),
            "custoEvitadoTotal": round(custo_tot, 2),
        },
        "custoEvitadoPorMes": {
            "labels": MES_LABELS,
            "values": [round(custo_mes.get(m, 0), 2) for m in MES_LABELS],
        },
        "evolucaoMensal": {
            "labels":       MES_LABELS,
            "atendimentos": [atend_mes.get(m, 0) for m in MES_LABELS],
            "resolvidos":   [resol_mes.get(m, 0) for m in MES_LABELS],
        },
        "atendimentosPorTipo": {
            "segments": [
                {"label": "REMOTO",     "value": len(remoto)},
                {"label": "PRESENCIAL", "value": len(all_rows) - len(remoto)},
            ]
        },
        "custoEvitadoPorHospital": hosp_rows,
        "custoEvitadoPorTecnico":  tec_rows,
    }


# ─── /api/nps ─────────────────────────────────────────────────────────────────
@app.get("/api/nps")
def get_nps(
    hospital: str | None = Query(None),
    tecnico:  str | None = Query(None),
    periodo:  str | None = Query(None),
):
    where, params = ["COALESCE(c.inativo,0)!=1"], []
    if hospital: where.append("cl.nome=?");                    params.append(hospital)
    if tecnico:  where.append("COALESCE(p.pes_nome,'')=?");    params.append(tecnico)
    p_c, p_p = period_clause(periodo)
    if p_c: where.append(p_c); params.extend(p_p)

    conn = get_db()
    try:
        try:
            rows = [dict(r) for r in conn.execute(f"""
                SELECT nrq.id AS quest_id, cl.nome AS hospital,
                       nrques.resposta, nrques.enunciado,
                       nrq.nota_min_detrator, nrq.nota_max_detrator,
                       nrq.nota_min_neutro,   nrq.nota_max_neutro
                FROM nps_resposta_questionario nrq
                JOIN nps_resposta_questao nrques ON nrques.nps_questionario=nrq.id
                JOIN chamado c  ON c.id=nrq.chamado
                JOIN clientes cl ON cl.id=c.cliente
                LEFT JOIN pessoa p ON p.pes_id=c.tecnico
                WHERE {' AND '.join(where)}
            """, params).fetchall()]
        except Exception:
            rows = []
    finally:
        conn.close()

    n_tot = len(rows)
    prom  = sum(1 for r in rows if r["resposta"] > r["nota_max_neutro"])
    detr  = sum(1 for r in rows if r["resposta"] <= r["nota_max_detrator"])
    nps   = round(((prom - detr) / n_tot * 100) if n_tot else 0, 2)

    hd: dict = defaultdict(lambda: {"notas": [], "prom": 0, "detr": 0})
    for r in rows:
        h = r["hospital"]
        hd[h]["notas"].append(r["resposta"])
        if r["resposta"] > r["nota_max_neutro"]:     hd[h]["prom"] += 1
        elif r["resposta"] <= r["nota_max_detrator"]: hd[h]["detr"] += 1

    hosp_nps = []
    for h, v in hd.items():
        n = len(v["notas"])
        s = round(((v["prom"] - v["detr"]) / n * 100) if n else 0, 1)
        hosp_nps.append({"hospital": h, "nps": s, "responderam": n, "total": n})
    hosp_nps.sort(key=lambda x: x["nps"], reverse=True)
    top10 = hosp_nps[:10]

    return {
        "npsGeral": nps, "npsTecnico": nps, "npsAssistencia": nps, "npsEquipamento": nps,
        "taxaResposta": {"responderam": n_tot, "total": n_tot, "pct": 100.0},
        "npsPorHospital": {
            "labels": [h["hospital"] for h in top10],
            "values": [h["nps"]     for h in top10],
        },
        "resultadosIndicadores": top10,
    }


# ─── /api/eficiencia ──────────────────────────────────────────────────────────
@app.get("/api/eficiencia")
def get_eficiencia(
    hospital: str | None = Query(None),
    tecnico:  str | None = Query(None),
    marca:    str | None = Query(None),
    periodo:  str | None = Query(None),
):
    rows = fetch_chamados(hospital=hospital, tecnico=tecnico,
                          marca=marca, periodo=periodo)
    corretiva: dict  = defaultdict(int)
    preventiva: dict = defaultdict(int)
    calibracao: dict = defaultdict(int)
    for r in rows:
        dt = safe_dt(r["data_criacao"])
        if dt:
            m = MES_LABELS[dt.month - 1]
            if r["solicitacao"] == 0:   corretiva[m]  += 1
            elif r["solicitacao"] == 1: preventiva[m] += 1
            else:                       calibracao[m] += 1

    eq_count: dict = defaultdict(int)
    for r in rows:
        eq_count[r["equipamento"]] += 1
    top_eq = sorted(eq_count.items(), key=lambda x: x[1], reverse=True)[:5]

    STATUS_LABEL = {
        0: "PENDENTE FORN.", 1: "EXECUTANDO", 5: "PENDENTE HOSP.",
        6: "REPROVADO", 7: "AGUARD.ENVIO PROPOSTA",
        8: "AGUARD.APROV.PROP.", 9: "AGUARD.PEÇAS",
    }
    pendentes = sorted(
        [r for r in rows if r["status"] not in (2, 3, 4)],
        key=lambda r: dias_aberto(r), reverse=True
    )[:10]
    pend_rows = [{
        "num":        f"CH-{r['chamado_id']:05d}",
        "hospital":   r["hospital"],
        "equipamento": r["equipamento"],
        "status":     STATUS_LABEL.get(r["status"], "PENDENTE FORN."),
        "tecnico":    r["tecnico"] or "SEM TÉCNICO",
        "diasAberto": dias_aberto(r),
        "prioridade": r["prioridade_nome"] or "BAIXA",
    } for r in pendentes]

    return {
        "uptimeGeral": 0, "menorUptime": {"pct": 0, "equipamento": "N/D"},
        "maiorMttr": {"valor": "N/D", "equipamento": "N/D"},
        "menorMtbf": {"valor": "N/D", "equipamento": "N/D"},
        "uptimePorFamilia": {"labels": [], "values": []},
        "uptimeTop10Criticos": {"labels": [], "values": []},
        "mtbfTop10Criticos":   {"labels": [], "values": []},
        "mttrTop10Criticos":   {"labels": [], "values": []},
        "chamadosPorMes": {
            "labels":    MES_LABELS,
            "corretiva":  [corretiva.get(m, 0)  for m in MES_LABELS],
            "preventiva": [preventiva.get(m, 0) for m in MES_LABELS],
            "calibracao": [calibracao.get(m, 0) for m in MES_LABELS],
        },
        "reincidencia": {
            "labels": [e[0] for e in top_eq],
            "values": [e[1] for e in top_eq],
        },
        "tempoMedioPorPrioridade": {"labels": [], "values": []},
        "chamadosPendentes": pend_rows,
    }


# ─── /api/produtividade ───────────────────────────────────────────────────────
@app.get("/api/produtividade")
def get_produtividade(
    hospital: str | None = Query(None),
    tecnico:  str | None = Query(None),
    periodo:  str | None = Query(None),
):
    rows = fetch_chamados(hospital=hospital, tecnico=tecnico, periodo=periodo)
    td: dict = defaultdict(lambda: {"total": 0, "concluidos": 0, "tempos": []})
    for r in rows:
        tec = r["tecnico"] or "SEM TÉCNICO"
        td[tec]["total"] += 1
        if r["status"] in STATUS_FINALIZADO:
            td[tec]["concluidos"] += 1
            d1, d2 = safe_dt(r["data_criacao"]), safe_dt(r["fechado_em"])
            if d1 and d2 and d2 > d1:
                td[tec]["tempos"].append((d2 - d1).total_seconds() / 3600)

    tec_rows = []
    for tec, v in td.items():
        taxa = round(v["concluidos"] / v["total"] * 100) if v["total"] else 0
        tm   = round(sum(v["tempos"]) / len(v["tempos"]), 1) if v["tempos"] else 0
        tec_rows.append({"tecnico": tec, "total": v["total"],
                          "concluidos": v["concluidos"], "taxa": taxa, "tempoMedio": tm})
    tec_rows.sort(key=lambda x: x["total"], reverse=True)

    mes_data: dict = defaultdict(int)
    for r in rows:
        dt = safe_dt(r["data_criacao"])
        if dt: mes_data[MES_LABELS[dt.month - 1]] += 1

    return {
        "kpis": {
            "totalChamados":    len(rows),
            "totalTecnicos":    len(td),
            "mediaPorTecnico":  round(len(rows) / len(td), 1) if td else 0,
        },
        "produtividadePorTecnico": tec_rows[:15],
        "chamadosPorMes": {
            "labels": MES_LABELS,
            "values": [mes_data.get(m, 0) for m in MES_LABELS],
        },
    }


# ─── /api/negocios ────────────────────────────────────────────────────────────
@app.get("/api/negocios")
def get_negocios(
    hospital: str | None = Query(None),
    marca:    str | None = Query(None),
    periodo:  str | None = Query(None),
):
    rows = fetch_chamados(hospital=hospital, marca=marca, periodo=periodo)
    TIPO_LABEL = {0: "CORRETIVA", 1: "PREVENTIVA"}
    tipo_count: dict = defaultdict(int)
    for r in rows: tipo_count[TIPO_LABEL.get(r["solicitacao"], "OUTROS")] += 1

    hd: dict = defaultdict(int)
    for r in rows: hd[r["hospital"]] += 1
    md: dict = defaultdict(int)
    for r in rows: md[r["marca"]] += 1

    return {
        "kpis": {"totalChamados": len(rows), "totalHospitais": len(hd), "totalMarcas": len(md)},
        "chamadosPorTipo": {"labels": list(tipo_count.keys()), "values": list(tipo_count.values())},
        "chamadosPorHospital": {
            "labels": [h[0] for h in sorted(hd.items(), key=lambda x: x[1], reverse=True)[:10]],
            "values": [h[1] for h in sorted(hd.items(), key=lambda x: x[1], reverse=True)[:10]],
        },
        "chamadosPorMarca": {
            "labels": [m[0] for m in sorted(md.items(), key=lambda x: x[1], reverse=True)[:10]],
            "values": [m[1] for m in sorted(md.items(), key=lambda x: x[1], reverse=True)[:10]],
        },
    }


# ─── /api/uptime ──────────────────────────────────────────────────────────────
@app.get("/api/uptime")
def get_uptime(
    hospital: str | None = Query(None),
    empresa:  str | None = Query(None),
    marca:    str | None = Query(None),
    periodo:  str | None = Query(None),
):
    conn = get_db()
    try:
        cl_where = ["COALESCE(cl.inativo,0)!=1"]
        cl_params: list = []
        if hospital: cl_where.append("cl.nome=?"); cl_params.append(hospital)

        clients = [dict(r) for r in conn.execute(
            f"SELECT cl.id, cl.nome AS hospital FROM clientes cl "
            f"WHERE {' AND '.join(cl_where)} ORDER BY cl.nome", cl_params
        ).fetchall()]

        p_clause, p_params_period = period_clause(periodo)
        clientes_out = []

        for c in clients:
            cid = c["id"]
            eq_where = ["ec.cliente=?","COALESCE(ec.inativo,0)!=1"]
            eq_params: list = [cid]
            if empresa:
                eq_where.append(
                    "ec.id IN (SELECT DISTINCT c2.equipamento FROM chamado c2 "
                    "JOIN empresa emp2 ON emp2.id=c2.empresa "
                    "WHERE emp2.nome=? AND COALESCE(c2.inativo,0)!=1)"
                )
                eq_params.append(empresa)

            total = conn.execute(
                f"SELECT COUNT(*) FROM equipamento_cliente ec WHERE {' AND '.join(eq_where)}",
                eq_params
            ).fetchone()[0]
            if total == 0:
                continue

            par_where = [
                "ec.cliente=?", "c.parada IS NOT NULL", "c.parada!=''",
                "(c.retomada IS NULL OR c.retomada='')", "COALESCE(c.inativo,0)!=1",
            ]
            par_params: list = [cid]
            if p_clause:
                par_where.append(p_clause.replace("c.created_on", "c.parada"))
                par_params.extend(p_params_period)

            parados = conn.execute(
                f"SELECT COUNT(DISTINCT ec.id) FROM chamado c "
                f"JOIN equipamento_cliente ec ON ec.id=c.equipamento "
                f"WHERE {' AND '.join(par_where)}", par_params
            ).fetchone()[0]

            clientes_out.append({
                "hospital":            c["hospital"],
                "razaoSocial":         c["hospital"],
                "uptime":              round((total - parados) / total * 100, 1),
                "equipamentosParados": parados,
                "totalEquipamentos":   total,
                "empresa":             empresa or "",
            })
    finally:
        conn.close()

    clientes_out.sort(key=lambda x: x["uptime"])
    return {"clientes": clientes_out}


# ─── /api/inventario ──────────────────────────────────────────────────────────
@app.get("/api/inventario")
def get_inventario(
    hospital: str | None = Query(None),
    marca:    str | None = Query(None),
    periodo:  str | None = Query(None),
):
    conn = get_db()
    try:
        eq_where = ["COALESCE(ec.inativo,0)!=1"]
        eq_params: list = []
        if hospital: eq_where.append("cl.nome=?"); eq_params.append(hospital)

        base_join = (
            "FROM equipamento_cliente ec "
            "JOIN clientes cl ON cl.id=ec.cliente "
            "JOIN equipamento eq ON eq.id=ec.equipamento "
        )
        base_cond = f"WHERE {' AND '.join(eq_where)}"

        def _cnt(extra=""):
            try:
                return conn.execute(
                    f"SELECT COUNT(*) {base_join} {base_cond} {extra}", eq_params
                ).fetchone()[0]
            except Exception:
                return 0

        total_eq     = _cnt()
        com_contrato = _cnt("AND COALESCE(ec.contrato,0)=1")
        sem_contrato = total_eq - com_contrato

        try:
            sit_rows = conn.execute(
                f"SELECT UPPER(COALESCE(ec.situacao,'N/D')) AS sit, COUNT(*) AS n "
                f"{base_join} {base_cond} GROUP BY sit", eq_params
            ).fetchall()
            sit_map = {r[0]: r[1] for r in sit_rows}
        except Exception:
            sit_map = {}

        por_situacao = {
            "vendido":      sit_map.get("VENDIDO", 0),
            "aluguel":      sit_map.get("ALUGUEL", 0),
            "comodato":     sit_map.get("COMODATO", 0),
            "emprestimo":   sit_map.get("EMPRÉSTIMO", sit_map.get("EMPRESTIMO", 0)),
            "demonstracao": sit_map.get("DEMONSTRAÇÃO", sit_map.get("DEMONSTRACAO", 0)),
        }

        em_garantia = _cnt("AND COALESCE(ec.garantia,0)=1")
        por_garantia = [
            {"label": "Em Garantia",   "value": em_garantia,            "color": "#22c55e"},
            {"label": "Fora Garantia", "value": total_eq - em_garantia, "color": "#ef4444"},
        ]

        try:
            crit_rows = conn.execute(
                f"SELECT COALESCE(ec.criticidade,0) AS crit, COUNT(*) AS n "
                f"{base_join} {base_cond} GROUP BY crit ORDER BY crit", eq_params
            ).fetchall()
            crit_map = {r[0]: r[1] for r in crit_rows}
            por_criticidade = [
                {"label": "Máximo Risco", "value": crit_map.get(1, 0), "color": "#ef4444"},
                {"label": "Alto Risco",   "value": crit_map.get(2, 0), "color": "#f59f00"},
                {"label": "Médio Risco",  "value": crit_map.get(3, 0), "color": "#3b82f6"},
                {"label": "Baixo Risco",  "value": crit_map.get(4, 0), "color": "#22c55e"},
            ]
        except Exception:
            por_criticidade = [
                {"label": l, "value": 0, "color": c}
                for l, c in [("Máximo Risco","#ef4444"),("Alto Risco","#f59f00"),
                              ("Médio Risco","#3b82f6"),("Baixo Risco","#22c55e")]
            ]

        try:
            hosp_rows = conn.execute(
                f"SELECT cl.nome AS hospital, "
                f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,''))='ALUGUEL' THEN 1 ELSE 0 END) AS aluguel, "
                f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,''))='COMODATO' THEN 1 ELSE 0 END) AS comodato, "
                f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,'')) IN ('EMPRÉSTIMO','EMPRESTIMO') THEN 1 ELSE 0 END) AS emprestimo, "
                f"COUNT(*) AS total "
                f"{base_join} {base_cond} GROUP BY cl.nome ORDER BY total DESC LIMIT 20",
                eq_params
            ).fetchall()
            top20 = [{"hospital": r[0], "aluguel": r[1], "comodato": r[2], "emprestimo": r[3]}
                     for r in hosp_rows]
        except Exception:
            top20 = []

        ch_rows = fetch_chamados(hospital=hospital)
        eq_cham: dict = defaultdict(int)
        for r in ch_rows: eq_cham[r.get("equipamento", "")] += 1
        aging_buckets: dict = defaultdict(int)
        for cnt in eq_cham.values():
            if cnt <= 5:       aging_buckets["< 1 ano"]   += 1
            elif cnt <= 15:    aging_buckets["1-3 anos"]  += 1
            elif cnt <= 30:    aging_buckets["3-5 anos"]  += 1
            elif cnt <= 60:    aging_buckets["5-10 anos"] += 1
            else:              aging_buckets["> 10 anos"] += 1
        aging_labels = ["< 1 ano","1-3 anos","3-5 anos","5-10 anos","> 10 anos"]
    finally:
        conn.close()

    return {
        "mediaIdade": "N/D", "maisAntigo": {"anos": 0, "nome": "N/D"},
        "maisNovo": {"meses": 0, "nome": "N/D"},
        "porSituacao": por_situacao, "porGarantia": por_garantia,
        "porCriticidade": por_criticidade,
        "idadePorChamados": {
            "labels": aging_labels,
            "values": [aging_buckets.get(l, 0) for l in aging_labels],
        },
        "idadePorValor": {"labels": aging_labels, "values": [0] * len(aging_labels)},
        "top20HospSituacao": top20,
        "aging": {"labels": aging_labels, "values": [aging_buckets.get(l, 0) for l in aging_labels]},
        "eol": {"data": "N/D", "equipamento": "N/D", "expirados": 0, "total": total_eq},
        "eos": {"data": "N/D", "equipamento": "N/D", "expiradosData": "N/D", "expiradosEq": "N/D"},
        "contrato": {"semContrato": sem_contrato, "comContrato": com_contrato},
    }


# ─── /api/rankings ────────────────────────────────────────────────────────────
@app.get("/api/rankings")
def get_rankings(
    hospital: str | None = Query(None),
    marca:    str | None = Query(None),
    periodo:  str | None = Query(None),
):
    rows = fetch_chamados(hospital=hospital, marca=marca, periodo=periodo)
    hd: dict = defaultdict(int)
    for r in rows: hd[r["hospital"]] += 1
    top_cham = sorted(hd.items(), key=lambda x: x[1], reverse=True)[:10]

    TIPO = {0: "CORRETIVA", 1: "PREVENTIVA"}
    tipo_count: dict = defaultdict(int)
    for r in rows: tipo_count[TIPO.get(r["solicitacao"], "OUTROS")] += 1

    conn = get_db()
    try:
        eq_where = ["COALESCE(ec.inativo,0)!=1"]
        eq_params: list = []
        if hospital: eq_where.append("cl.nome=?"); eq_params.append(hospital)

        eq_rows = conn.execute(
            f"SELECT cl.nome AS hospital, COUNT(*) AS total "
            f"FROM equipamento_cliente ec JOIN clientes cl ON cl.id=ec.cliente "
            f"WHERE {' AND '.join(eq_where)} GROUP BY cl.nome ORDER BY total DESC LIMIT 10",
            eq_params
        ).fetchall()

        def _cnt_col(cond):
            try:
                return conn.execute(
                    f"SELECT COUNT(*) FROM equipamento_cliente WHERE COALESCE(inativo,0)!=1 AND {cond}"
                ).fetchone()[0]
            except Exception:
                return 0

        total_equip  = conn.execute("SELECT COUNT(*) FROM equipamento_cliente WHERE COALESCE(inativo,0)!=1").fetchone()[0]
        em_aluguel   = _cnt_col("UPPER(COALESCE(situacao,''))='ALUGUEL'")
        em_comodato  = _cnt_col("UPPER(COALESCE(situacao,''))='COMODATO'")
        sem_contrato = _cnt_col("COALESCE(contrato,0)=0")
        em_garantia  = _cnt_col("COALESCE(garantia,0)=1")
        max_risco    = _cnt_col("COALESCE(criticidade,0)=1")

        par_where = [
            "c.parada IS NOT NULL","c.parada!=''",
            "(c.retomada IS NULL OR c.retomada='')","COALESCE(c.inativo,0)!=1",
        ]
        par_params: list = []
        if hospital: par_where.append("cl.nome=?"); par_params.append(hospital)
        if marca:    par_where.append("ma.nome=?"); par_params.append(marca)
        p_c, p_p = period_clause(periodo)
        if p_c: par_where.append(p_c.replace("c.created_on","c.parada")); par_params.extend(p_p)

        par_rows = conn.execute(
            f"SELECT cl.nome AS hospital, COUNT(DISTINCT ec.id) AS parados "
            f"FROM chamado c "
            f"JOIN equipamento_cliente ec ON ec.id=c.equipamento "
            f"JOIN clientes cl ON cl.id=ec.cliente "
            f"JOIN marca ma ON ma.id=c.marca "
            f"WHERE {' AND '.join(par_where)} "
            f"GROUP BY cl.nome ORDER BY parados DESC LIMIT 10",
            par_params
        ).fetchall()

        fam_total = {r[0]: r[1] for r in conn.execute("""
            SELECT COALESCE(f.nome,'N/D') AS familia, COUNT(*) AS total
            FROM equipamento_cliente ec
            JOIN equipamento eq ON eq.id=ec.equipamento
            LEFT JOIN familia f ON f.id=eq.familia
            WHERE COALESCE(ec.inativo,0)!=1 GROUP BY familia
        """).fetchall()}

        fam_par = {r[0]: r[1] for r in conn.execute("""
            SELECT COALESCE(f.nome,'N/D') AS familia, COUNT(DISTINCT ec.id) AS parados
            FROM chamado c
            JOIN equipamento_cliente ec ON ec.id=c.equipamento
            JOIN equipamento eq ON eq.id=ec.equipamento
            LEFT JOIN familia f ON f.id=eq.familia
            WHERE c.parada IS NOT NULL AND c.parada!=''
              AND (c.retomada IS NULL OR c.retomada='')
              AND COALESCE(c.inativo,0)!=1 GROUP BY familia
        """).fetchall()}

        fam_uptime = sorted(
            [(fam, round((tot - fam_par.get(fam, 0)) / tot * 100, 1))
             for fam, tot in fam_total.items() if tot > 0],
            key=lambda x: x[1]
        )[:10]
    finally:
        conn.close()

    return {
        "totalEquipamentos":  total_equip,
        "maximoRisco":        max_risco,
        "emGarantia":         em_garantia,
        "semContrato":        sem_contrato,
        "emAluguel":          em_aluguel,
        "emComodato":         em_comodato,
        "chamadosPorHospital": {
            "labels": [h[0] for h in top_cham],
            "values": [h[1] for h in top_cham],
        },
        "equipamentosPorHospital": {
            "labels": [r[0] for r in eq_rows],
            "values": [r[1] for r in eq_rows],
        },
        "uptimePorFamilia": {
            "labels": [f[0] for f in fam_uptime],
            "values": [f[1] for f in fam_uptime],
        },
        "paradosPorHospital": {
            "labels": [r[0] for r in par_rows],
            "values": [r[1] for r in par_rows],
        },
        "chamadosPorTipo": {
            "labels": list(tipo_count.keys()),
            "values": list(tipo_count.values()),
        },
    }


# ══════════════════════════════════════════════════════════════════════════════
#  ENDPOINTS ZOHO-DASHBOARD
# ══════════════════════════════════════════════════════════════════════════════

def _zoho_eq_where(
    conn,
    hospital: str | None,
    empresa:  str | None,
    fabricante: str | None,
    familia:   str | None,
    ativo:     str | None,
) -> tuple[str, list]:
    """Monta WHERE + params para consultas de equipamento_cliente no contexto zoho."""
    # empresa no zoho pode ser empresa de serviço (chamado.empresa)
    # OU grupo/rede do cliente (clientes.grupo / clientes.razao_social)
    # Aplicamos como filtro de clientes via subquery defensiva.
    conds  = ["COALESCE(ec.inativo,0)!=1"]
    params: list = []

    if hospital:
        conds.append("cl.nome=?"); params.append(hospital)

    if fabricante:
        # tenta via equipamento → marca
        try:
            conn.execute("SELECT 1 FROM equipamento eq JOIN marca ma ON ma.id=eq.marca LIMIT 1")
            conds.append("eq.marca=(SELECT id FROM marca WHERE nome=? LIMIT 1)")
            params.append(fabricante)
        except Exception:
            pass

    if familia:
        conds.append("eq.familia=(SELECT id FROM familia WHERE nome=? LIMIT 1)")
        params.append(familia)

    if ativo:
        conds.append("UPPER(COALESCE(ec.situacao,''))=UPPER(?)")
        params.append(ativo)

    if empresa:
        # Tenta filtrar por grupo/rede do cliente
        cliente_sub = _empresa_to_cliente_subquery(conn, empresa)
        if cliente_sub:
            conds.append(f"ec.cliente IN ({cliente_sub})")
            params.append(empresa)

    return " AND ".join(conds), params


def _empresa_to_cliente_subquery(conn, empresa: str) -> str | None:
    """
    Retorna uma subquery que mapeia 'empresa' (grupo hospitalar) para IDs de clientes.
    Tenta múltiplas colunas em ordem de prioridade.
    """
    # 1. Coluna grupo / rede / razao_social em clientes
    for col in ("grupo", "rede", "razao_social", "nome_grupo", "rede_id"):
        try:
            r = conn.execute(
                f"SELECT COUNT(*) FROM clientes WHERE {col}=? AND COALESCE(inativo,0)!=1",
                [empresa]
            ).fetchone()
            if r and r[0] > 0:
                return f"SELECT id FROM clientes WHERE {col}=? AND COALESCE(inativo,0)!=1"
        except Exception:
            continue

    # 2. Busca por nome parcial
    try:
        kw = empresa.split()[0]  # primeira palavra (ex: "REDE")
        r = conn.execute(
            f"SELECT COUNT(*) FROM clientes WHERE nome LIKE ? AND COALESCE(inativo,0)!=1",
            [f"%{kw}%"]
        ).fetchone()
        if r and r[0] > 0:
            return f"SELECT id FROM clientes WHERE nome LIKE '%{kw}%' AND COALESCE(inativo,0)!=1"
    except Exception:
        pass

    # 3. Fallback: filtra pela empresa de serviço nos chamados
    return None


def _chamado_empresa_filter(empresa: str | None) -> tuple[str, list]:
    """WHERE fragment para filtrar chamados pela empresa (serviço ou grupo hospitalar)."""
    if not empresa:
        return "", []
    # primeiro tenta como empresa de serviço
    return "emp.nome=?", [empresa]


def _zoho_parados(conn) -> int:
    try:
        return conn.execute(
            "SELECT COUNT(DISTINCT c.equipamento) FROM chamado c "
            "WHERE c.parada IS NOT NULL AND c.parada!='' "
            "AND (c.retomada IS NULL OR c.retomada='') AND COALESCE(c.inativo,0)!=1"
        ).fetchone()[0]
    except Exception:
        return 0


def _zoho_top_fabricantes(conn, eq_where: str, eq_params: list) -> dict:
    """Top 10 fabricantes por equipamentos ativos."""
    fab_rows = []
    # Tenta via equipamento.marca
    for join_sql in [
        (
            "FROM equipamento_cliente ec "
            "JOIN clientes cl ON cl.id=ec.cliente "
            "JOIN equipamento eq ON eq.id=ec.equipamento "
            "JOIN marca ma ON ma.id=eq.marca "
        ),
        (
            "FROM equipamento_cliente ec "
            "JOIN clientes cl ON cl.id=ec.cliente "
            "JOIN equipamento eq ON eq.id=ec.equipamento "
            "JOIN marca ma ON ma.id=ec.marca "   # se marca tb estiver em ec
        ),
    ]:
        try:
            fab_rows = conn.execute(
                f"SELECT ma.nome, COUNT(*) AS n {join_sql} WHERE {eq_where} "
                f"GROUP BY ma.nome ORDER BY n DESC LIMIT 10",
                eq_params
            ).fetchall()
            if fab_rows:
                break
        except Exception:
            continue

    if not fab_rows:
        # Fallback via chamados
        try:
            fab_rows = conn.execute(
                "SELECT ma.nome, COUNT(DISTINCT c.equipamento) AS n "
                "FROM chamado c JOIN marca ma ON ma.id=c.marca "
                "WHERE COALESCE(c.inativo,0)!=1 GROUP BY ma.nome ORDER BY n DESC LIMIT 10"
            ).fetchall()
        except Exception:
            pass

    values = [r[1] for r in fab_rows]
    media  = round(sum(values) / len(values)) if values else 0
    return {
        "labels": [r[0] for r in fab_rows],
        "values": values,
        "media":  media,
    }


def _zoho_redes(conn) -> int:
    """Conta redes de hospitais distintas."""
    for col in ("rede_id", "grupo", "rede", "nome_grupo", "grupo_id"):
        try:
            n = conn.execute(
                f"SELECT COUNT(DISTINCT {col}) FROM clientes "
                f"WHERE {col} IS NOT NULL AND COALESCE(inativo,0)!=1"
            ).fetchone()[0]
            if n > 0:
                return n
        except Exception:
            continue
    return 0


def _zoho_hosp_por_rede(conn) -> dict:
    """Hospitais agrupados por rede."""
    for col in ("rede_id", "grupo", "rede", "nome_grupo"):
        try:
            rows = conn.execute(
                f"SELECT COALESCE(CAST({col} AS TEXT),'SEM REDE') AS rede, COUNT(*) AS n "
                f"FROM clientes WHERE COALESCE(inativo,0)!=1 AND {col} IS NOT NULL "
                f"GROUP BY {col} ORDER BY n DESC LIMIT 10"
            ).fetchall()
            if rows:
                return {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]}
        except Exception:
            continue
    return {"labels": [], "values": []}


# ─── /api/zoho/filtros ────────────────────────────────────────────────────────
@app.get("/api/zoho/filtros")
def get_zoho_filtros():
    conn = get_db()
    try:
        def q(sql):
            try:
                return [r[0] for r in conn.execute(sql).fetchall() if r[0]]
            except Exception:
                return []

        return {
            "hospital":    q("SELECT DISTINCT cl.nome FROM clientes cl WHERE COALESCE(cl.inativo,0)!=1 ORDER BY cl.nome"),
            "fabricante":  q("SELECT DISTINCT ma.nome FROM marca ma ORDER BY ma.nome"),
            "empresa":     q("SELECT DISTINCT emp.nome FROM empresa emp WHERE COALESCE(emp.inativo,0)!=1 ORDER BY emp.nome"),
            "equipamento": q("SELECT DISTINCT eq.nome FROM equipamento eq ORDER BY eq.nome"),
            "familia":     q("SELECT DISTINCT f.nome FROM familia f ORDER BY f.nome"),
            "ativo":       ["ALUGUEL","COMODATO","VENDIDO","EMPRÉSTIMO","DEMONSTRAÇÃO"],
            "distribuidores": q("SELECT DISTINCT emp.nome FROM empresa emp WHERE COALESCE(emp.inativo,0)!=1 ORDER BY emp.nome"),
            "tipoChamado": ["CORRETIVA","PREVENTIVA","OUTROS"],
        }
    finally:
        conn.close()


# ─── /api/zoho/resumo ─────────────────────────────────────────────────────────
@app.get("/api/zoho/resumo")
def get_zoho_resumo(
    empresa:     str | None = Query(None),
    hospital:    str | None = Query(None),
    fabricante:  str | None = Query(None),
    familia:     str | None = Query(None),
    equipamento: str | None = Query(None),
    ativo:       str | None = Query(None),
    tipoChamado: str | None = Query(None),
    periodo:     str | None = Query(None),
):
    conn = get_db()
    try:
        # ── base equipamentos ──
        eq_cond, eq_params = _zoho_eq_where(conn, hospital, empresa, fabricante, familia, ativo)
        base_from = (
            "FROM equipamento_cliente ec "
            "JOIN clientes cl ON cl.id=ec.cliente "
            "JOIN equipamento eq ON eq.id=ec.equipamento "
        )

        total_eq = conn.execute(
            f"SELECT COUNT(*) {base_from} WHERE {eq_cond}", eq_params
        ).fetchone()[0]

        n_hosp = conn.execute(
            f"SELECT COUNT(DISTINCT ec.cliente) {base_from} WHERE {eq_cond}", eq_params
        ).fetchone()[0]

        n_redes = _zoho_redes(conn)

        n_fab = conn.execute("SELECT COUNT(DISTINCT id) FROM marca").fetchone()[0]

        n_dist = 0
        try:
            n_dist = conn.execute(
                "SELECT COUNT(DISTINCT id) FROM empresa WHERE COALESCE(inativo,0)!=1"
            ).fetchone()[0]
        except Exception:
            pass

        parados_total = _zoho_parados(conn)
        uptime_geral  = round((total_eq - parados_total) / total_eq * 100, 1) if total_eq else 0

        # ── top 10 hospitais ativos (stacked) ──
        top10_rows = conn.execute(
            f"SELECT cl.nome, "
            f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,''))='ALUGUEL'  THEN 1 ELSE 0 END) AS aluguel, "
            f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,''))='COMODATO' THEN 1 ELSE 0 END) AS comodato, "
            f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,''))='VENDIDO'  THEN 1 ELSE 0 END) AS vendido, "
            f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,'')) NOT IN ('ALUGUEL','COMODATO','VENDIDO') THEN 1 ELSE 0 END) AS outros, "
            f"COUNT(*) AS total "
            f"{base_from} WHERE {eq_cond} GROUP BY cl.nome ORDER BY total DESC LIMIT 10",
            eq_params
        ).fetchall()

        top10_labels   = [r[0] for r in top10_rows]
        top10_datasets = [
            {"label": "ALUGUEL",  "values": [r[1] for r in top10_rows], "color": "#1565c0"},
            {"label": "COMODATO", "values": [r[2] for r in top10_rows], "color": "#00838f"},
            {"label": "VENDIDO",  "values": [r[3] for r in top10_rows], "color": "#e91e8c"},
            {"label": "OUTROS",   "values": [r[4] for r in top10_rows], "color": "#7b1fa2"},
        ]

        top_fabricantes = _zoho_top_fabricantes(conn, eq_cond, eq_params)

        # ── fornecedor por hospital ──
        forn_rows = conn.execute(
            "SELECT cl.nome, COUNT(DISTINCT c.empresa) AS forn "
            "FROM chamado c JOIN clientes cl ON cl.id=c.cliente "
            "WHERE COALESCE(c.inativo,0)!=1 GROUP BY cl.nome ORDER BY forn DESC LIMIT 10"
        ).fetchall()
        fornecedor_por_hospital = {
            "labels": [r[0] for r in forn_rows],
            "values": [r[1] for r in forn_rows],
        }

        # ── hospitais por rede ──
        hosp_por_rede = _zoho_hosp_por_rede(conn)

        # ── evolução chamados (12 meses) ──
        cutoff_12m = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
        ev_cham_rows = conn.execute(
            "SELECT strftime('%Y-%m', created_on) AS mes, COUNT(*) AS n "
            "FROM chamado WHERE COALESCE(inativo,0)!=1 AND created_on>=? "
            "GROUP BY mes ORDER BY mes", [cutoff_12m]
        ).fetchall()
        ev_cham_map = {r[0]: r[1] for r in ev_cham_rows}
        ev_labels, ev_cham_values = _ev_12m(ev_cham_map)

        # ── evolução ativos (12 meses) ──
        ev_ativ_values = [0] * 12
        for col in ("created_on","data_instalacao","data_cadastro","criado_em","data_entrada"):
            try:
                ev_ativ_rows = conn.execute(
                    f"SELECT strftime('%Y-%m', {col}) AS mes, COUNT(*) AS n "
                    f"FROM equipamento_cliente "
                    f"WHERE COALESCE(inativo,0)!=1 AND {col}>=? "
                    f"GROUP BY mes ORDER BY mes", [cutoff_12m]
                ).fetchall()
                if ev_ativ_rows:
                    ev_ativ_map     = {r[0]: r[1] for r in ev_ativ_rows}
                    _, ev_ativ_values = _ev_12m(ev_ativ_map)
                    break
            except Exception:
                continue

        # ── chamados por dia da semana ──
        dia_rows = conn.execute(
            "SELECT CAST(strftime('%w', created_on) AS INTEGER) AS dia, COUNT(*) AS n "
            "FROM chamado WHERE COALESCE(inativo,0)!=1 GROUP BY dia ORDER BY dia"
        ).fetchall()
        dia_map = {r[0]: r[1] for r in dia_rows}
        chamados_por_dia = {"labels": DIA_LABELS, "values": [dia_map.get(i, 0) for i in range(7)]}

        # ── KPIs operacionais (via chamados) ──
        cham_rows = fetch_chamados(
            hospital=hospital, empresa=empresa, familia=familia,
            equipamento=equipamento, tipo_chamado=tipoChamado, periodo=periodo
        )
        total_cham  = len(cham_rows)
        finalizados = len([r for r in cham_rows if r["status"] in STATUS_FINALIZADO])
        pct_fin     = round(finalizados / total_cham * 100, 1) if total_cham else 0

        km_total, tempo_total = 0, 0
        try:
            km_total = int(conn.execute(
                "SELECT COALESCE(SUM(km_rodados),0) FROM chamado WHERE COALESCE(inativo,0)!=1"
            ).fetchone()[0])
        except Exception:
            pass
        try:
            tempo_total = int(conn.execute(
                "SELECT COALESCE(SUM(tempo_poupado),0) FROM chamado WHERE COALESCE(inativo,0)!=1"
            ).fetchone()[0])
        except Exception:
            tempo_total = sum(r.get("custo_evitado", 0) for r in cham_rows)

        # ── top 10 hospitais com mais chamados ──
        hd: dict = defaultdict(int)
        for r in cham_rows: hd[r["hospital"]] += 1
        top10_cham = sorted(hd.items(), key=lambda x: x[1], reverse=True)[:10]
        top10_hosp_cham = {"labels": [h[0] for h in top10_cham], "values": [h[1] for h in top10_cham]}

        # ── top 10 equipamentos com mais ordens ──
        eqd: dict = defaultdict(int)
        for r in cham_rows: eqd[r["equipamento"]] += 1
        top10_eq = sorted(eqd.items(), key=lambda x: x[1], reverse=True)[:10]
        top10_eq_ordens = {"labels": [e[0] for e in top10_eq], "values": [e[1] for e in top10_eq]}

        # ── todas empresas cadastradas ──
        emp_rows = conn.execute(
            "SELECT emp.nome, COUNT(DISTINCT c.cliente) AS hospitais, "
            "COUNT(DISTINCT c.equipamento) AS equipamentos, COUNT(*) AS chamados "
            "FROM chamado c JOIN empresa emp ON emp.id=c.empresa "
            "WHERE COALESCE(c.inativo,0)!=1 GROUP BY emp.nome ORDER BY chamados DESC"
        ).fetchall()
        todas_empresas = [
            {"empresa": r[0], "hospitais": r[1], "equipamentos": r[2], "chamados": r[3]}
            for r in emp_rows
        ]

    finally:
        conn.close()

    return {
        "totalEquipamentosAtivos": total_eq,
        "redesHospitais":          n_redes,
        "hospitais":               n_hosp,
        "fabricantes":             n_fab,
        "distribuidores":          n_dist,
        "uptimeGeral":             uptime_geral,
        "top10HospitaisAtivos":    {"labels": top10_labels, "datasets": top10_datasets},
        "topFabricantes":          top_fabricantes,
        "fornecedorPorHospital":   fornecedor_por_hospital,
        "hospitaisPorRede":        hosp_por_rede,
        "evolucaoChamados":        {"labels": ev_labels, "values": ev_cham_values},
        "evolucaoAtivos":          {"labels": ev_labels, "values": ev_ativ_values},
        "chamadosPorDia":          chamados_por_dia,
        "finalizados":             finalizados,
        "totalChamados":           total_cham,
        "percentualFinalizados":   pct_fin,
        "kmRodados":               km_total,
        "tempoPoupado":            tempo_total,
        "top10HospitaisChamados":  top10_hosp_cham,
        "top10EquipamentosOrdens": top10_eq_ordens,
        "todasEmpresas":           todas_empresas,
    }


# ─── /api/zoho/rededor ────────────────────────────────────────────────────────
@app.get("/api/zoho/rededor")
def get_zoho_rededor(
    empresa:     str | None = Query(None),
    hospital:    str | None = Query(None),
    fabricante:  str | None = Query(None),
    familia:     str | None = Query(None),
    equipamento: str | None = Query(None),
    ativo:       str | None = Query(None),
    tipoChamado: str | None = Query(None),
    periodo:     str | None = Query(None),
):
    conn = get_db()
    try:
        eq_cond, eq_params = _zoho_eq_where(conn, hospital, empresa, fabricante, familia, ativo)
        base_from = (
            "FROM equipamento_cliente ec "
            "JOIN clientes cl ON cl.id=ec.cliente "
            "JOIN equipamento eq ON eq.id=ec.equipamento "
        )

        total_eq = conn.execute(
            f"SELECT COUNT(*) {base_from} WHERE {eq_cond}", eq_params
        ).fetchone()[0]

        n_hosp = conn.execute(
            f"SELECT COUNT(DISTINCT ec.cliente) {base_from} WHERE {eq_cond}", eq_params
        ).fetchone()[0]

        n_emp = conn.execute(
            f"SELECT COUNT(DISTINCT c.empresa) "
            f"FROM chamado c JOIN clientes cl ON cl.id=c.cliente "
            f"WHERE COALESCE(c.inativo,0)!=1 "
            + (f"AND cl.nome=?" if hospital else ""),
            ([hospital] if hospital else [])
        ).fetchone()[0]

        parados_local = conn.execute(
            f"SELECT COUNT(DISTINCT c.equipamento) "
            f"FROM chamado c "
            f"JOIN equipamento_cliente ec ON ec.id=c.equipamento "
            f"{base_from.replace('FROM equipamento_cliente ec', '').strip()} "
            f"WHERE {eq_cond} "
            f"AND c.parada IS NOT NULL AND c.parada!='' "
            f"AND (c.retomada IS NULL OR c.retomada='') "
            f"AND COALESCE(c.inativo,0)!=1",
            eq_params
        ).fetchone()[0] if total_eq > 0 else 0
        uptime_geral = round((total_eq - parados_local) / total_eq * 100, 1) if total_eq else 0

        # ── stacked top 10 ──
        top10_rows = conn.execute(
            f"SELECT cl.nome, "
            f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,''))='ALUGUEL'  THEN 1 ELSE 0 END), "
            f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,''))='COMODATO' THEN 1 ELSE 0 END), "
            f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,''))='VENDIDO'  THEN 1 ELSE 0 END), "
            f"SUM(CASE WHEN UPPER(COALESCE(ec.situacao,'')) NOT IN ('ALUGUEL','COMODATO','VENDIDO') THEN 1 ELSE 0 END), "
            f"COUNT(*) AS total "
            f"{base_from} WHERE {eq_cond} GROUP BY cl.nome ORDER BY total DESC LIMIT 10",
            eq_params
        ).fetchall()
        top10_labels   = [r[0] for r in top10_rows]
        top10_datasets = [
            {"label": "ALUGUEL",  "values": [r[1] for r in top10_rows], "color": "#1565c0"},
            {"label": "COMODATO", "values": [r[2] for r in top10_rows], "color": "#00838f"},
            {"label": "VENDIDO",  "values": [r[3] for r in top10_rows], "color": "#e91e8c"},
            {"label": "OUTROS",   "values": [r[4] for r in top10_rows], "color": "#7b1fa2"},
        ]

        top_fabricantes = _zoho_top_fabricantes(conn, eq_cond, eq_params)

        # ── evolução chamados / ativos ──
        cham_rows = fetch_chamados(
            hospital=hospital, empresa=empresa, familia=familia,
            equipamento=equipamento, tipo_chamado=tipoChamado, periodo=periodo
        )
        cutoff_12m = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
        ev_cham_map = defaultdict(int)
        for r in cham_rows:
            dt = safe_dt(r["data_criacao"])
            if dt and dt >= datetime.fromisoformat(cutoff_12m):
                ev_cham_map[dt.strftime("%Y-%m")] += 1
        ev_labels, ev_cham_values = _ev_12m(dict(ev_cham_map))

        ev_ativ_values = [0] * 12
        for col in ("created_on","data_instalacao","data_cadastro","criado_em","data_entrada"):
            try:
                ev_ativ_rows = conn.execute(
                    f"SELECT strftime('%Y-%m', {col}) AS mes, COUNT(*) AS n "
                    f"FROM equipamento_cliente ec "
                    f"JOIN clientes cl ON cl.id=ec.cliente "
                    f"WHERE {eq_cond} AND {col}>=? "
                    f"GROUP BY mes ORDER BY mes",
                    eq_params + [cutoff_12m]
                ).fetchall()
                if ev_ativ_rows:
                    ev_ativ_map   = {r[0]: r[1] for r in ev_ativ_rows}
                    _, ev_ativ_values = _ev_12m(ev_ativ_map)
                    break
            except Exception:
                continue

        # ── chamados últimos 60 dias por hospital ──
        cutoff_60d = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d")
        ult60_cham = [r for r in cham_rows if (safe_dt(r["data_criacao"]) or datetime.min) >= datetime.fromisoformat(cutoff_60d)]
        hd_60: dict = defaultdict(int)
        for r in ult60_cham: hd_60[r["hospital"]] += 1
        top10_60 = sorted(hd_60.items(), key=lambda x: x[1], reverse=True)[:10]
        chamados_ult60 = {"labels": [h[0] for h in top10_60], "values": [h[1] for h in top10_60]}

        # ── top 10 equipamentos mais ordens ──
        eqd: dict = defaultdict(int)
        for r in cham_rows: eqd[r["equipamento"]] += 1
        top10_eq = sorted(eqd.items(), key=lambda x: x[1], reverse=True)[:10]
        top10_eq_ordens = {"labels": [e[0] for e in top10_eq], "values": [e[1] for e in top10_eq]}

        # ── Donuts ──
        total_cham  = len(cham_rows)
        rem         = sum(1 for r in cham_rows if r["remoto"] == 1)
        rem_res     = sum(1 for r in cham_rows if r["remoto"] == 1 and r["status"] in STATUS_FINALIZADO)

        solucao_remota = {
            "labels": ["Remoto Resolvido", "Remoto Não Resolvido", "Presencial"],
            "values": [rem_res, rem - rem_res, total_cham - rem],
            "colors": ["#22c55e", "#f59f00", "#1565c0"],
        }

        TIPO = {0: "CORRETIVA", 1: "PREVENTIVA"}
        tipo_cnt: dict = defaultdict(int)
        for r in cham_rows: tipo_cnt[TIPO.get(r["solicitacao"], "OUTROS")] += 1
        tipo_chamado_donut = {
            "labels": list(tipo_cnt.keys()),
            "values": list(tipo_cnt.values()),
            "colors": ["#1565c0", "#00838f", "#e91e8c", "#7b1fa2"],
        }

        com_contr = sum(1 for r in cham_rows if r["contrato"] == 1)
        chamados_contrato = {
            "labels": ["Com Contrato", "Sem Contrato"],
            "values": [com_contr, total_cham - com_contr],
            "colors": ["#22c55e", "#ef4444"],
        }

        com_falha = sum(1 for r in cham_rows if r["falha_op_infra"] == 1)
        falha_operacional = {
            "labels": ["Com Falha Operacional", "Sem Falha"],
            "values": [com_falha, total_cham - com_falha],
            "colors": ["#e91e8c", "#9ca3af"],
        }

        # ── Tabela Fornecedor × Hospital × Equipamento ──
        try:
            tab_rows = conn.execute(
                "SELECT emp.nome AS fornecedor, cl.nome AS hospital, eq.nome AS equipamento, "
                "SUM(CASE WHEN c.status NOT IN (2,3,4,10) THEN 1 ELSE 0 END) AS aberto, "
                "SUM(CASE WHEN c.status=9 THEN 1 ELSE 0 END) AS aguardando "
                "FROM chamado c "
                "JOIN empresa emp ON emp.id=c.empresa "
                "JOIN clientes cl ON cl.id=c.cliente "
                "JOIN equipamento_cliente ec ON ec.id=c.equipamento "
                "JOIN equipamento eq ON eq.id=ec.equipamento "
                f"WHERE COALESCE(c.inativo,0)!=1 "
                + (f"AND cl.nome=? " if hospital else "")
                + (f"AND emp.nome=? " if empresa else "")
                + "GROUP BY emp.nome, cl.nome, eq.nome ORDER BY aberto DESC LIMIT 50",
                ([hospital] if hospital else []) + ([empresa] if empresa else [])
            ).fetchall()
            tabela_fornecedor = [
                {"fornecedor": r[0], "hospital": r[1], "equipamento": r[2],
                 "aberto": r[3], "aguardando": r[4]}
                for r in tab_rows
            ]
        except Exception:
            tabela_fornecedor = []

    finally:
        conn.close()

    return {
        "totalEquipamentosAtivos": total_eq,
        "hospitais":               n_hosp,
        "empresas":                n_emp,
        "uptimeGeral":             uptime_geral,
        "top10HospitaisAtivos":    {"labels": top10_labels, "datasets": top10_datasets},
        "topFabricantes":          top_fabricantes,
        "evolucaoChamados":        {"labels": ev_labels, "values": ev_cham_values},
        "evolucaoAtivos":          {"labels": ev_labels, "values": ev_ativ_values},
        "chamadosUltimos60Dias":   chamados_ult60,
        "top10EquipamentosOrdens": top10_eq_ordens,
        "solucaoRemota":           solucao_remota,
        "tipoChamado":             tipo_chamado_donut,
        "chamadosContrato":        chamados_contrato,
        "falhaOperacional":        falha_operacional,
        "tabelaFornecedor":        tabela_fornecedor,
    }
