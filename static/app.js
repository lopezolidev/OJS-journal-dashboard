(() => {
  const state = {
    report: null,
    view: "articles",
    filter: "all",
    search: "",
    timerId: null,
    missingChart: null,
    completionChart: null,
  };

  const els = {
    journalLabel: document.getElementById("journalLabel"),
    lastUpdated: document.getElementById("lastUpdated"),
    refreshInterval: document.getElementById("refreshInterval"),
    refreshBtn: document.getElementById("refreshBtn"),
    exportCsvBtn: document.getElementById("exportCsvBtn"),
    errorBanner: document.getElementById("errorBanner"),
    kpiTotalArticles: document.getElementById("kpiTotalArticles"),
    kpiArticlesSub: document.getElementById("kpiArticlesSub"),
    kpiTotalAuthors: document.getElementById("kpiTotalAuthors"),
    kpiAuthorsSub: document.getElementById("kpiAuthorsSub"),
    kpiMissingOrcid: document.getElementById("kpiMissingOrcid"),
    kpiMissingAffiliation: document.getElementById("kpiMissingAffiliation"),
    kpiMissingIdentity: document.getElementById("kpiMissingIdentity"),
    kpiMissingKeywords: document.getElementById("kpiMissingKeywords"),
    completionPercent: document.getElementById("completionPercent"),
    countArticlesTab: document.getElementById("countArticlesTab"),
    countAuthorsTab: document.getElementById("countAuthorsTab"),
    articlesView: document.getElementById("articlesView"),
    authorsView: document.getElementById("authorsView"),
    searchInput: document.getElementById("searchInput"),
    filterChips: document.getElementById("filterChips"),
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function makeBadge(text, variant = "neutral") {
    return el("span", `badge badge-${variant}`, text);
  }

  function matchesFilter(item, isAuthorIssue) {
    const f = state.filter;
    if (f === "all") return true;
    if (f === "complete") return isAuthorIssue ? false : item.isComplete;
    if (f === "incomplete") return isAuthorIssue ? true : !item.isComplete;
    if (isAuthorIssue) {
      return Boolean(item.flags && item.flags[f]);
    }
    return Boolean(item.missingSummary && item.missingSummary[f]);
  }

  function matchesSearch(textParts) {
    const q = state.search.trim().toLowerCase();
    if (!q) return true;
    return textParts.some((part) => String(part || "").toLowerCase().includes(q));
  }

  function getFilteredArticles() {
    if (!state.report) return [];
    return state.report.articles.filter((article) => {
      if (!matchesFilter(article, false)) return false;
      const authorTexts = article.authors.flatMap((a) => [
        a.fullName,
        a.email,
        a.orcid,
        ...(a.affiliations || []),
      ]);
      return matchesSearch([
        article.id,
        article.title,
        article.stageLabel,
        ...article.keywords,
        ...authorTexts,
      ]);
    });
  }

  function getFilteredAuthorIssues() {
    if (!state.report) return [];
    return state.report.authorIssues.filter((issue) => {
      if (state.filter === "complete") return false;
      if (state.filter === "missing_keywords") return false;
      if (!matchesFilter(issue, true)) return false;
      return matchesSearch([
        issue.submissionId,
        issue.articleTitle,
        issue.authorName,
        issue.email,
        issue.orcid,
        ...(issue.affiliations || []),
      ]);
    });
  }

  function renderKpis(report) {
    const { summary } = report;
    const fc = summary.fieldCounts;
    const identityTotal =
      fc.missing_given_name + fc.missing_family_name + fc.missing_email;

    els.journalLabel.textContent = report.journalPath || "—";
    els.lastUpdated.textContent = new Date(report.generatedAt).toLocaleTimeString("es-ES");
    els.kpiTotalArticles.textContent = summary.totalArticles;
    els.kpiArticlesSub.textContent = `${summary.incompleteArticles} con faltantes · ${summary.completeArticles} completos`;
    els.kpiTotalAuthors.textContent = summary.totalAuthors;
    els.kpiAuthorsSub.textContent = `${summary.incompleteAuthors} con faltantes · ${summary.completeAuthors} completos`;
    els.kpiMissingOrcid.textContent = fc.missing_orcid;
    els.kpiMissingAffiliation.textContent = fc.missing_affiliation;
    els.kpiMissingIdentity.textContent = identityTotal;
    els.kpiMissingKeywords.textContent = fc.missing_keywords;

    const pct = summary.totalArticles
      ? Math.round((summary.completeArticles / summary.totalArticles) * 100)
      : 0;
    els.completionPercent.textContent = `${pct}% completos`;
  }

  function renderCharts(report) {
    if (typeof window.Chart === "undefined") return;
    const { summary } = report;
    const fc = summary.fieldCounts;

    const barLabels = [
      "ORCID",
      "Institución",
      "Apellido",
      "Nombre",
      "Correo",
      "Palabras clave",
    ];
    const barFilterKeys = [
      "missing_orcid",
      "missing_affiliation",
      "missing_family_name",
      "missing_given_name",
      "missing_email",
      "missing_keywords",
    ];
    const barData = barFilterKeys.map((k) => fc[k] || 0);

    const barCanvas = document.getElementById("missingFieldsChart");
    if (state.missingChart) {
      state.missingChart.data.datasets[0].data = barData;
      state.missingChart.update();
    } else {
      state.missingChart = new window.Chart(barCanvas, {
        type: "bar",
        data: {
          labels: barLabels,
          datasets: [
            {
              label: "Registros con dato faltante",
              data: barData,
              backgroundColor: [
                "#dc2626",
                "#ea580c",
                "#d97706",
                "#ca8a04",
                "#2563eb",
                "#7c3aed",
              ],
              borderRadius: 6,
            },
          ],
        },
        options: {
          indexAxis: "y",
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { x: { beginAtZero: true, ticks: { precision: 0 } } },
          onClick: (_event, elements) => {
            if (!elements.length) return;
            const key = barFilterKeys[elements[0].index];
            setFilter(key);
          },
        },
      });
    }

    const donutCanvas = document.getElementById("completionChart");
    const donutData = [summary.completeArticles, summary.incompleteArticles];
    if (state.completionChart) {
      state.completionChart.data.datasets[0].data = donutData;
      state.completionChart.update();
    } else {
      state.completionChart = new window.Chart(donutCanvas, {
        type: "doughnut",
        data: {
          labels: ["Completos (100%)", "Con metadatos faltantes"],
          datasets: [
            {
              data: donutData,
              backgroundColor: ["#16a34a", "#dc2626"],
              borderWidth: 0,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: "bottom" } },
        },
      });
    }
  }

  function renderArticlesView(articles) {
    els.articlesView.innerHTML = "";
    if (!articles.length) {
      els.articlesView.appendChild(
        el("div", "empty-state", "No hay artículos que coincidan con los filtros seleccionados.")
      );
      return;
    }

    for (const article of articles) {
      const card = el(
        "article",
        `article-card ${article.isComplete ? "is-complete" : ""}`
      );

      const header = el("div", "article-header");
      const titleBlock = el("div");
      titleBlock.appendChild(el("h3", "article-title", `#${article.id} — ${article.title}`));

      const meta = el("div", "article-meta");
      meta.appendChild(el("span", "", `Etapa: ${article.stageLabel}`));
      meta.appendChild(el("span", "", `Estado: ${article.statusLabel}`));
      meta.appendChild(el("span", "", `Autores: ${article.authorCount}`));
      if (article.urlWorkflow) {
        const link = el("a", "link-btn", "Abrir en OJS ↗");
        link.href = article.urlWorkflow;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        meta.appendChild(link);
      }
      titleBlock.appendChild(meta);
      header.appendChild(titleBlock);

      const summaryBadges = el("div", "badge-row");
      if (article.isComplete) {
        summaryBadges.appendChild(makeBadge("Metadatos completos", "ok"));
      } else {
        if (article.missingKeywords) {
          summaryBadges.appendChild(makeBadge("Falta Palabras clave", "danger"));
        }
        if (article.authorCount === 0) {
          summaryBadges.appendChild(makeBadge("Sin autores", "danger"));
        } else if (article.incompleteAuthorCount > 0) {
          summaryBadges.appendChild(
            makeBadge(`${article.incompleteAuthorCount} autor(es) incompleto(s)`, "danger")
          );
        }
      }
      header.appendChild(summaryBadges);
      card.appendChild(header);

      const kwText = article.keywords.length
        ? `Palabras clave: ${article.keywords.join(", ")}`
        : "Palabras clave: — (Faltante)";
      card.appendChild(
        el("div", `keywords-line ${article.missingKeywords ? "missing-cell" : ""}`, kwText)
      );

      if (article.authors.length) {
        const tableWrap = el("div", "table-wrap");
        const table = el("table");
        const thead = el("thead");
        const headRow = el("tr");
        ["Autor", "Nombre", "Apellido", "Institución", "ORCID", "Correo", "Faltantes"].forEach(
          (col) => headRow.appendChild(el("th", "", col))
        );
        thead.appendChild(headRow);
        table.appendChild(thead);

        const tbody = el("tbody");
        for (const author of article.authors) {
          const tr = el("tr");
          tr.appendChild(el("td", "", author.fullName));
          tr.appendChild(
            el(
              "td",
              author.flags.missing_given_name ? "missing-cell" : "",
              author.givenName || "Falta"
            )
          );
          tr.appendChild(
            el(
              "td",
              author.flags.missing_family_name ? "missing-cell" : "",
              author.familyName || "Falta"
            )
          );
          tr.appendChild(
            el(
              "td",
              author.flags.missing_affiliation ? "missing-cell" : "",
              author.affiliations.length ? author.affiliations.join("; ") : "Falta"
            )
          );
          tr.appendChild(
            el(
              "td",
              author.flags.missing_orcid ? "missing-cell" : "",
              author.orcid || "Falta"
            )
          );
          tr.appendChild(
            el(
              "td",
              author.flags.missing_email ? "missing-cell" : "",
              author.email || "Falta"
            )
          );

          const missingTd = el("td");
          const badges = el("div", "badge-row");
          if (author.isComplete) {
            badges.appendChild(makeBadge("Completo", "ok"));
          } else {
            author.missingFields.forEach((f) => badges.appendChild(makeBadge(f, "danger")));
          }
          missingTd.appendChild(badges);
          tr.appendChild(missingTd);
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        tableWrap.appendChild(table);
        card.appendChild(tableWrap);
      }

      els.articlesView.appendChild(card);
    }
  }

  function renderAuthorsView(issues) {
    els.authorsView.innerHTML = "";
    if (!issues.length) {
      els.authorsView.appendChild(
        el("div", "empty-state", "No hay autores con metadatos faltantes bajo este filtro.")
      );
      return;
    }

    const panel = el("div", "panel table-wrap");
    const table = el("table");
    const thead = el("thead");
    const headRow = el("tr");
    ["Autor", "Artículo", "Correo", "Institución", "ORCID", "Metadatos faltantes", "OJS"].forEach(
      (col) => headRow.appendChild(el("th", "", col))
    );
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = el("tbody");
    for (const issue of issues) {
      const tr = el("tr");
      tr.appendChild(el("td", "", issue.authorName));
      tr.appendChild(el("td", "", `#${issue.submissionId} — ${issue.articleTitle}`));
      tr.appendChild(
        el("td", issue.flags.missing_email ? "missing-cell" : "", issue.email || "Falta")
      );
      tr.appendChild(
        el(
          "td",
          issue.flags.missing_affiliation ? "missing-cell" : "",
          issue.affiliations.length ? issue.affiliations.join("; ") : "Falta"
        )
      );
      tr.appendChild(
        el("td", issue.flags.missing_orcid ? "missing-cell" : "", issue.orcid || "Falta")
      );

      const missingTd = el("td");
      const badges = el("div", "badge-row");
      issue.missingFields.forEach((f) => badges.appendChild(makeBadge(f, "danger")));
      missingTd.appendChild(badges);
      tr.appendChild(missingTd);

      const linkTd = el("td");
      if (issue.urlWorkflow) {
        const link = el("a", "link-btn", "Editar ↗");
        link.href = issue.urlWorkflow;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        linkTd.appendChild(link);
      } else {
        linkTd.textContent = "—";
      }
      tr.appendChild(linkTd);
      tbody.appendChild(tr);
    }

    table.appendChild(tbody);
    panel.appendChild(table);
    els.authorsView.appendChild(panel);
  }

  function renderAll() {
    if (!state.report) return;
    renderKpis(state.report);
    renderCharts(state.report);

    const filteredArticles = getFilteredArticles();
    const filteredIssues = getFilteredAuthorIssues();

    els.countArticlesTab.textContent = filteredArticles.length;
    els.countAuthorsTab.textContent = filteredIssues.length;

    renderArticlesView(filteredArticles);
    renderAuthorsView(filteredIssues);

    els.articlesView.classList.toggle("hidden", state.view !== "articles");
    els.authorsView.classList.toggle("hidden", state.view !== "authors");
  }

  function setFilter(filterKey) {
    state.filter = filterKey;
    document.querySelectorAll("#filterChips .chip").forEach((chip) => {
      chip.classList.toggle("active", chip.dataset.filter === filterKey);
    });
    renderAll();
  }

  function setView(viewName) {
    state.view = viewName;
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    renderAll();
  }

  function exportCsv() {
    if (!state.report) return;
    const rows = [
      [
        "ID Envio",
        "Titulo Articulo",
        "Palabras Clave Faltantes",
        "Autor",
        "Nombre",
        "Apellido",
        "Institucion",
        "ORCID",
        "Correo",
        "Faltantes Autor",
      ],
    ];

    for (const article of getFilteredArticles()) {
      if (!article.authors.length) {
        rows.push([
          article.id,
          article.title,
          article.missingKeywords ? "SI" : "NO",
          "(Sin autores)",
          "",
          "",
          "",
          "",
          "",
          "Sin autores registrados",
        ]);
        continue;
      }
      for (const author of article.authors) {
        rows.push([
          article.id,
          article.title,
          article.missingKeywords ? "SI" : "NO",
          author.fullName,
          author.givenName,
          author.familyName,
          author.affiliations.join("; "),
          author.orcid,
          author.email,
          author.missingFields.join(" | "),
        ]);
      }
    }

    const csv = rows
      .map((r) => r.map((cell) => `"${String(cell ?? "").replace(/"/g, '""')}"`).join(","))
      .join("\n");
    const blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `auditoria-metadatos-${state.report.journalPath || "ojs"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function fetchAudit() {
    els.refreshBtn.disabled = true;
    els.refreshBtn.textContent = "Actualizando...";
    try {
      const resp = await fetch("/api/audit", { cache: "no-store" });
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.error || `Error HTTP ${resp.status}`);
      }
      els.errorBanner.classList.add("hidden");
      els.errorBanner.textContent = "";
      state.report = data;
      renderAll();
    } catch (err) {
      els.errorBanner.textContent = err.message || "Error al consultar el backend.";
      els.errorBanner.classList.remove("hidden");
    } finally {
      els.refreshBtn.disabled = false;
      els.refreshBtn.textContent = "Actualizar ahora";
    }
  }

  function configureAutoRefresh() {
    if (state.timerId) {
      clearInterval(state.timerId);
      state.timerId = null;
    }
    const ms = Number(els.refreshInterval.value);
    if (ms > 0) {
      state.timerId = setInterval(fetchAudit, ms);
    }
  }

  document.querySelectorAll("#filterChips .chip").forEach((chip) => {
    chip.addEventListener("click", () => setFilter(chip.dataset.filter));
  });
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => setView(btn.dataset.view));
  });
  els.searchInput.addEventListener("input", (e) => {
    state.search = e.target.value;
    renderAll();
  });
  els.refreshBtn.addEventListener("click", fetchAudit);
  els.exportCsvBtn.addEventListener("click", exportCsv);
  els.refreshInterval.addEventListener("change", configureAutoRefresh);

  configureAutoRefresh();
  fetchAudit();
})();
