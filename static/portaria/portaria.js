(function () {
  const cfg = window.PORTARIA_CONFIG;
  let sentidoAtual = "ENTRADA";
  let metodoAtual = "MANUAL";
  let pessoaAtual = null;
  let solicitacaoAtualId = null;
  let pollingTimer = null;
  let autoScanTimer = null;
  let streamCamera = null;
  let emRequisicaoCamera = false;

  const els = {
    btnEntrada: document.getElementById("btn-sentido-entrada"),
    btnSaida: document.getElementById("btn-sentido-saida"),
    tabBtns: document.querySelectorAll(".tab-btn"),
    tabCamera: document.getElementById("tab-camera"),
    tabManual: document.getElementById("tab-manual"),
    tabVisitante: document.getElementById("tab-visitante"),
    barcodeInput: document.getElementById("barcode-input"),
    btnBarcodeConsultar: document.getElementById("btn-barcode-consultar"),
    video: document.getElementById("camera-video"),
    canvas: document.getElementById("camera-canvas"),
    cameraStatus: document.getElementById("camera-status"),
    autoStatus: document.getElementById("auto-status"),
    btnCapturar: document.getElementById("btn-capturar"),
    btnToggleCamera: document.getElementById("btn-toggle-camera"),
    chkAutoScan: document.getElementById("chk-auto-scan"),
    inputBuscaManual: document.getElementById("input-busca-manual"),
    btnBuscarManual: document.getElementById("btn-buscar-manual"),
    listaManual: document.getElementById("lista-resultados-manual"),
    badgeMetodo: document.getElementById("badge-metodo"),
    estadoVazio: document.getElementById("estado-vazio"),
    estadoNaoRec: document.getElementById("estado-nao-reconhecido"),
    msgNaoRec: document.getElementById("msg-nao-reconhecido"),
    painelPessoa: document.getElementById("painel-pessoa"),
    pessoaFoto: document.getElementById("pessoa-foto"),
    pessoaNome: document.getElementById("pessoa-nome"),
    pessoaTipo: document.getElementById("pessoa-tipo-badge"),
    pessoaMenor: document.getElementById("pessoa-menor-badge"),
    pessoaConfianca: document.getElementById("pessoa-confianca-badge"),
    pessoaMatricula: document.getElementById("pessoa-matricula"),
    pessoaCurso: document.getElementById("pessoa-curso"),
    pessoaModalidade: document.getElementById("pessoa-modalidade"),
    pessoaTurno: document.getElementById("pessoa-turno"),
    boxAvaliacao: document.getElementById("box-avaliacao"),
    avaliacaoTitulo: document.getElementById("avaliacao-titulo"),
    avaliacaoRegra: document.getElementById("avaliacao-regra"),
    avaliacaoAlertas: document.getElementById("avaliacao-alertas"),
    boxSaidaMenor: document.getElementById("box-saida-menor"),
    solBadge: document.getElementById("sol-status-badge"),
    solRespInfo: document.getElementById("sol-responsavel-info"),
    inputMotivoSaida: document.getElementById("input-motivo-saida"),
    btnSolicitarWhatsapp: document.getElementById("btn-solicitar-whatsapp"),
    solStatusArea: document.getElementById("sol-status-area"),
    solStatusTexto: document.getElementById("sol-status-texto"),
    solTimerTexto: document.getElementById("sol-timer-texto"),
    solSimulacaoArea: document.getElementById("sol-simulacao-area"),
    btnSimAutorizar: document.getElementById("btn-simular-autorizar"),
    btnSimNegar: document.getElementById("btn-simular-negar"),
    inputPlaca: document.getElementById("input-placa-acesso"),
    inputObs: document.getElementById("input-obs-acesso"),
    btnLiberar: document.getElementById("btn-liberar"),
    btnNegar: document.getElementById("btn-negar"),
    btnLimpar: document.getElementById("btn-limpar"),
    btnIrManual: document.getElementById("btn-ir-manual"),
    btnIrVisitante: document.getElementById("btn-ir-visitante"),
    btnVisLiberar: document.getElementById("btn-vis-liberar"),
    btnVisNegar: document.getElementById("btn-vis-negar"),
    tabelaRegistros: document.getElementById("tabela-ultimos-registros"),
    toast: document.getElementById("toast")
  };

  function getCookie(name) {
    const cookies = document.cookie ? document.cookie.split(";") : [];
    for (let i = 0; i < cookies.length; i++) {
      const c = cookies[i].trim();
      if (c.startsWith(name + "=")) {
        return decodeURIComponent(c.substring(name.length + 1));
      }
    }
    return "";
  }

  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.style.display = "block";
    setTimeout(() => {
      els.toast.style.display = "none";
    }, 3600);
  }

  function criarElemento(tag, classe, texto) {
    const el = document.createElement(tag);
    if (classe) el.className = classe;
    if (texto !== undefined && texto !== null) el.textContent = String(texto);
    return el;
  }

  function criarCelula(texto) {
    return criarElemento("td", "", texto);
  }

  function formatarSegundos(seg) {
    const m = Math.floor(seg / 60);
    const s = seg % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function ativarTab(tabId) {
    els.tabBtns.forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabId);
    });
    [els.tabCamera, els.tabManual, els.tabVisitante].forEach((panel) => {
      panel.classList.toggle("hidden", panel.id !== tabId);
    });
  }

  async function iniciarCamera() {
    if (streamCamera) {
      streamCamera.getTracks().forEach((t) => t.stop());
      streamCamera = null;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      els.cameraStatus.textContent = "Navegador sem suporte à câmera (use Plano B Manual)";
      return;
    }
    try {
      els.cameraStatus.textContent = "Solicitando permissão da câmera...";
      streamCamera = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
        audio: false
      });
      els.video.srcObject = streamCamera;
      els.cameraStatus.textContent = "Câmera pronta";
    } catch (err) {
      els.cameraStatus.textContent = "Câmera indisponível (use Plano B Manual)";
    }
  }

  function pararPolling() {
    if (pollingTimer) {
      clearInterval(pollingTimer);
      pollingTimer = null;
    }
  }

  function limparSelecao() {
    pararPolling();
    pessoaAtual = null;
    solicitacaoAtualId = null;
    els.estadoVazio.classList.remove("hidden");
    els.estadoNaoRec.classList.add("hidden");
    els.painelPessoa.classList.add("hidden");
    els.badgeMetodo.textContent = "Aguardando";
    els.badgeMetodo.className = "badge badge-neutral";
    els.inputObs.value = "";
    els.inputPlaca.value = "";
  }

  function renderizarSolicitacao(sol) {
    if (!sol) {
      els.solBadge.textContent = "Sem solicitação";
      els.solBadge.className = "badge badge-neutral";
      els.solStatusArea.classList.add("hidden");
      pararPolling();
      return;
    }

    solicitacaoAtualId = sol.id;
    els.solStatusArea.classList.remove("hidden");

    const mapBadge = {
      PENDENTE: ["badge-warning", "Aguardando responsável"],
      AUTORIZADA: ["badge-ok", "Autorizada pelo responsável"],
      NEGADA: ["badge-danger", "Negada pelo responsável"],
      EXPIRADA: ["badge-danger", "Expirada (10 min)"]
    };
    const [cls, label] = mapBadge[sol.status] || ["badge-neutral", sol.status_display];
    els.solBadge.className = `badge ${cls}`;
    els.solBadge.textContent = label;
    els.solStatusTexto.textContent = `Motivo: ${sol.motivo} • Solicitado às ${sol.data_hora_solicitacao}`;

    if (sol.status === "PENDENTE") {
      els.solTimerTexto.textContent = `Expira em ${formatarSegundos(sol.segundos_restantes)} (atualizando a cada 3s...)`;
      if (els.solSimulacaoArea) {
        els.solSimulacaoArea.classList.remove("hidden");
      }
      iniciarPolling(sol.id);
    } else {
      els.solTimerTexto.textContent = sol.data_hora_resposta
        ? `Finalizada em ${sol.data_hora_resposta}`
        : "";
      if (els.solSimulacaoArea) {
        els.solSimulacaoArea.classList.add("hidden");
      }
      pararPolling();
    }
  }

  function iniciarPolling(solId) {
    if (pollingTimer) return;
    pollingTimer = setInterval(async () => {
      try {
        const resp = await fetch(`${cfg.urls.solicitacaoBase}${solId}/status/`);
        if (!resp.ok) return;
        const data = await resp.json();
        const sol = data.solicitacao;
        renderizarSolicitacao(sol);
        if (sol.status !== "PENDENTE" && pessoaAtual) {
          await recarregarPessoaAtual();
        }
      } catch (e) {
        // Ignora falha transitória de rede durante polling
      }
    }, 3000);
  }

  function renderizarPessoa(pessoa, metodo) {
    pessoaAtual = pessoa;
    metodoAtual = metodo;

    els.estadoVazio.classList.add("hidden");
    els.estadoNaoRec.classList.add("hidden");
    els.painelPessoa.classList.remove("hidden");

    els.badgeMetodo.textContent = metodo === "FACIAL" ? "Reconhecimento Facial" : "Busca Manual";
    els.badgeMetodo.className = "badge badge-info";

    if (pessoa.foto_url) {
      els.pessoaFoto.src = pessoa.foto_url;
      els.pessoaFoto.classList.remove("hidden");
    } else {
      els.pessoaFoto.src = "";
      els.pessoaFoto.classList.add("hidden");
    }

    els.pessoaNome.textContent = pessoa.nome;
    els.pessoaTipo.textContent = pessoa.tipo_display;
    els.pessoaMenor.classList.toggle("hidden", !pessoa.menor_de_idade);

    if (pessoa.confianca !== null && pessoa.confianca !== undefined) {
      els.pessoaConfianca.textContent = `Confiança ${pessoa.confianca}%`;
      els.pessoaConfianca.classList.remove("hidden");
    } else {
      els.pessoaConfianca.classList.add("hidden");
    }

    els.pessoaMatricula.textContent = pessoa.matricula || pessoa.documento || "-";
    els.pessoaCurso.textContent = pessoa.curso || "-";
    els.pessoaModalidade.textContent = pessoa.modalidade_display || "-";
    els.pessoaTurno.textContent = pessoa.turno_display || "-";

    if (pessoa.veiculos && pessoa.veiculos.length > 0 && !els.inputPlaca.value) {
      els.inputPlaca.value = pessoa.veiculos[0].placa;
    }

    const av = pessoa.avaliacao;
    els.boxAvaliacao.className = `alert-box alert-${av.nivel_alerta}`;
    els.avaliacaoRegra.textContent = `Regra aplicada (${sentidoAtual}): ${av.regra_nome}`;
    els.avaliacaoAlertas.replaceChildren();
    if (av.alertas && av.alertas.length > 0) {
      els.avaliacaoTitulo.textContent =
        av.nivel_alerta === "danger" ? "Atenção — Bloqueio / Alerta Crítico" : "Alerta de Horário / Regra";
      av.alertas.forEach((msg) => {
        const li = document.createElement("li");
        li.textContent = msg;
        els.avaliacaoAlertas.appendChild(li);
      });
    } else {
      els.avaliacaoTitulo.textContent = "Dentro do horário permitido";
    }

    const mostrarBlocoMenor = pessoa.menor_de_idade && pessoa.tipo === "ALUNO" && sentidoAtual === "SAIDA";
    els.boxSaidaMenor.classList.toggle("hidden", !mostrarBlocoMenor);

    if (mostrarBlocoMenor) {
      if (pessoa.responsavel) {
        const lgpdTxt = pessoa.responsavel.consentimento_lgpd ? "Consentimento LGPD OK" : "SEM consentimento LGPD";
        els.solRespInfo.textContent = `Responsável: ${pessoa.responsavel.nome} (${pessoa.responsavel.vinculo}) • WhatsApp: ${pessoa.responsavel.telefone} • ${lgpdTxt}`;
      } else {
        els.solRespInfo.textContent = "Atenção: aluno menor sem responsável cadastrado no sistema.";
      }
      renderizarSolicitacao(pessoa.solicitacao_saida);
    } else {
      pararPolling();
    }

    els.btnLiberar.disabled = !av.pode_liberar;
  }

  async function recarregarPessoaAtual() {
    if (!pessoaAtual) return;
    const resp = await fetch(`${cfg.urls.detalheBase}${pessoaAtual.id}/?sentido=${sentidoAtual}`);
    if (!resp.ok) return;
    const data = await resp.json();
    renderizarPessoa(data.pessoa, metodoAtual);
  }

  async function capturarEIdentificar() {
    if (emRequisicaoCamera) return;
    if (!streamCamera || !els.video.videoWidth) {
      els.cameraStatus.textContent = "Câmera sem sinal — use Busca Manual";
      return;
    }

    emRequisicaoCamera = true;
    els.cameraStatus.textContent = "Analisando rosto...";
    try {
      els.canvas.width = els.video.videoWidth;
      els.canvas.height = els.video.videoHeight;
      const ctx = els.canvas.getContext("2d");
      ctx.drawImage(els.video, 0, 0, els.canvas.width, els.canvas.height);
      const dataUrl = els.canvas.toDataURL("image/jpeg", 0.85);

      const resp = await fetch(cfg.urls.identificar, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken")
        },
        body: JSON.stringify({ imagem: dataUrl, sentido: sentidoAtual })
      });
      const data = await resp.json();
      if (data.status === "reconhecido") {
        els.cameraStatus.textContent = `Reconhecido: ${data.pessoa.nome}`;
        renderizarPessoa(data.pessoa, "FACIAL");
      } else if (data.status === "nao_reconhecido") {
        els.cameraStatus.textContent = "Rosto não reconhecido";
        pessoaAtual = null;
        els.estadoVazio.classList.add("hidden");
        els.painelPessoa.classList.add("hidden");
        els.estadoNaoRec.classList.remove("hidden");
        els.msgNaoRec.textContent = data.mensagem || "Rosto não reconhecido.";
      } else {
        els.cameraStatus.textContent = data.mensagem || "Nenhum rosto detectado";
      }
    } catch (err) {
      els.cameraStatus.textContent = "Erro ao enviar imagem";
    } finally {
      emRequisicaoCamera = false;
    }
  }

  async function consultarCodigoBarras() {
    const codigo = (els.barcodeInput.value || "").trim();
    if (!codigo) {
      showToast("Informe ou leia um código de barras.", true);
      els.barcodeInput.focus();
      return;
    }

    try {
      const resp = await fetch(cfg.urls.buscarCodigo, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken")
        },
        body: JSON.stringify({ codigo, sentido: sentidoAtual })
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        showToast(data.erro || "Código de barras não encontrado.", true);
        els.barcodeInput.focus();
        els.barcodeInput.select();
        return;
      }
      renderizarPessoa(data.pessoa, "MANUAL");
      showToast(`Pessoa identificada pelo código de barras: ${data.pessoa.nome}`);
      els.barcodeInput.value = "";
      els.barcodeInput.focus();
    } catch (e) {
      showToast("Não foi possível consultar o código de barras. Tente novamente.", true);
      els.barcodeInput.focus();
    }
  }

  async function buscarManual() {
    const q = els.inputBuscaManual.value.trim();
    els.listaManual.replaceChildren();
    if (q.length < 2) {
      els.listaManual.appendChild(
        criarElemento("p", "muted", "Digite ao menos 2 caracteres.")
      );
      return;
    }
    const resp = await fetch(`${cfg.urls.buscar}?q=${encodeURIComponent(q)}&sentido=${sentidoAtual}`);
    const data = await resp.json();
    if (!data.resultados || data.resultados.length === 0) {
      els.listaManual.appendChild(
        criarElemento("p", "muted", "Nenhuma pessoa encontrada.")
      );
      return;
    }
    data.resultados.forEach((p) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "search-item";

      const info = document.createElement("div");
      info.appendChild(criarElemento("strong", "", p.nome));
      info.appendChild(document.createElement("br"));
      info.appendChild(
        criarElemento(
          "small",
          "muted",
          `${p.tipo_display} • ${p.matricula || p.documento || "S/ID"} • ${p.curso || "-"}`
        )
      );

      const badge = criarElemento("span", "badge badge-neutral", p.turno_display);
      btn.append(info, badge);
      btn.addEventListener("click", () => renderizarPessoa(p, "MANUAL"));
      els.listaManual.appendChild(btn);
    });
  }

  function adicionarLinhaRegistro(reg) {
    const tr = document.createElement("tr");
    const badgeCls = reg.decisao === "Liberado" ? "badge-ok" : "badge-danger";

    tr.appendChild(criarCelula(reg.data_hora));

    const tdPessoa = document.createElement("td");
    tdPessoa.appendChild(criarElemento("strong", "", reg.pessoa));
    tr.appendChild(tdPessoa);

    tr.appendChild(criarCelula("-"));
    tr.appendChild(criarCelula(reg.sentido));
    tr.appendChild(
      criarCelula(metodoAtual === "FACIAL" ? "Reconhecimento Facial" : "Busca Manual")
    );

    const tdDecisao = document.createElement("td");
    tdDecisao.appendChild(criarElemento("span", `badge ${badgeCls}`, reg.decisao));
    tr.appendChild(tdDecisao);

    const tdAtraso = document.createElement("td");
    if (reg.atraso) {
      tdAtraso.appendChild(criarElemento("span", "badge badge-warning", "ATRASO"));
    }
    tr.appendChild(tdAtraso);

    els.tabelaRegistros.prepend(tr);
  }

  async function registrarDecisao(decisao) {
    if (!pessoaAtual) return;
    const resp = await fetch(cfg.urls.registrarAcesso, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCookie("csrftoken")
      },
      body: JSON.stringify({
        pessoa_id: pessoaAtual.id,
        sentido: sentidoAtual,
        metodo: metodoAtual,
        decisao: decisao,
        placa: els.inputPlaca.value.trim(),
        observacao: els.inputObs.value.trim()
      })
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      showToast(data.erro || "Não foi possível registrar o acesso.");
      return;
    }
    adicionarLinhaRegistro(data.registro);
    let msg = `Acesso ${data.registro.decisao.toLowerCase()} para ${data.registro.pessoa}.`;
    if (data.aviso_whatsapp && data.aviso_whatsapp.ok) {
      msg += " Responsável avisado via WhatsApp.";
    }
    showToast(msg);
    limparSelecao();
  }

  async function registrarVisitante(decisao) {
    const nome = document.getElementById("vis-nome").value.trim();
    const documento = document.getElementById("vis-documento").value.trim();
    const destino = document.getElementById("vis-destino").value.trim();
    const placa = document.getElementById("vis-placa").value.trim();
    const modelo = document.getElementById("vis-modelo").value.trim();
    const observacao = document.getElementById("vis-obs").value.trim();

    const resp = await fetch(cfg.urls.registrarVisitante, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCookie("csrftoken")
      },
      body: JSON.stringify({
        nome,
        documento,
        destino,
        placa,
        modelo,
        observacao,
        sentido: sentidoAtual,
        decisao
      })
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      showToast(data.erro || "Preencha os campos obrigatórios do visitante.");
      return;
    }
    showToast(data.mensagem);
    document.getElementById("form-visitante").reset();
    setTimeout(() => window.location.reload(), 800);
  }

  async function enviarSolicitacaoWhatsapp() {
    if (!pessoaAtual) return;
    const motivo = els.inputMotivoSaida.value.trim() || "Solicitação de saída antecipada na portaria";
    const resp = await fetch(cfg.urls.criarSolicitacao, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCookie("csrftoken")
      },
      body: JSON.stringify({ aluno_id: pessoaAtual.id, motivo })
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      showToast(data.erro || "Falha ao criar solicitação de saída.");
      return;
    }
    showToast("Solicitação registrada! Aguardando resposta do responsável.");
    await recarregarPessoaAtual();
  }

  async function simularRespostaWhatsapp(acao) {
    if (!solicitacaoAtualId) return;
    const resp = await fetch(`${cfg.urls.solicitacaoBase}${solicitacaoAtualId}/simular/`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCookie("csrftoken")
      },
      body: JSON.stringify({ acao })
    });
    const data = await resp.json();
    if (data.ok) {
      showToast(`Resposta simulada: ${data.solicitacao.status_display}`);
      await recarregarPessoaAtual();
    } else {
      showToast((data.resultado && data.resultado.motivo) || "Erro na simulação.");
    }
  }

  // Event listeners
  els.btnEntrada.addEventListener("click", async () => {
    sentidoAtual = "ENTRADA";
    els.btnEntrada.className = "sentido-btn active-entrada";
    els.btnSaida.className = "sentido-btn";
    await recarregarPessoaAtual();
  });

  els.btnSaida.addEventListener("click", async () => {
    sentidoAtual = "SAIDA";
    els.btnSaida.className = "sentido-btn active-saida";
    els.btnEntrada.className = "sentido-btn";
    await recarregarPessoaAtual();
  });

  els.tabBtns.forEach((b) => {
    b.addEventListener("click", () => ativarTab(b.dataset.tab));
  });

  els.btnCapturar.addEventListener("click", capturarEIdentificar);
  els.btnToggleCamera.addEventListener("click", iniciarCamera);
  els.chkAutoScan.addEventListener("change", () => {
    if (els.chkAutoScan.checked) {
      els.autoStatus.classList.remove("hidden");
      autoScanTimer = setInterval(capturarEIdentificar, 3000);
    } else {
      els.autoStatus.classList.add("hidden");
      clearInterval(autoScanTimer);
      autoScanTimer = null;
    }
  });

  if (els.btnBarcodeConsultar) {
    els.btnBarcodeConsultar.addEventListener("click", consultarCodigoBarras);
  }
  if (els.barcodeInput) {
    els.barcodeInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        consultarCodigoBarras();
      }
    });
  }

  els.btnBuscarManual.addEventListener("click", buscarManual);
  els.inputBuscaManual.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      buscarManual();
    }
  });

  els.btnLiberar.addEventListener("click", () => registrarDecisao("LIBERADO"));
  els.btnNegar.addEventListener("click", () => registrarDecisao("NEGADO"));
  els.btnLimpar.addEventListener("click", limparSelecao);
  els.btnIrManual.addEventListener("click", () => {
    ativarTab("tab-manual");
    els.inputBuscaManual.focus();
  });
  els.btnIrVisitante.addEventListener("click", () => ativarTab("tab-visitante"));

  els.btnVisLiberar.addEventListener("click", () => registrarVisitante("LIBERADO"));
  els.btnVisNegar.addEventListener("click", () => registrarVisitante("NEGADO"));

  els.btnSolicitarWhatsapp.addEventListener("click", enviarSolicitacaoWhatsapp);
  if (els.btnSimAutorizar) {
    els.btnSimAutorizar.addEventListener("click", () => simularRespostaWhatsapp("AUTORIZAR"));
  }
  if (els.btnSimNegar) {
    els.btnSimNegar.addEventListener("click", () => simularRespostaWhatsapp("NEGAR"));
  }

  iniciarCamera();
  if (els.barcodeInput) {
    els.barcodeInput.focus();
  }
})();
