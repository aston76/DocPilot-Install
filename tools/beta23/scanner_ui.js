export function ScannerPanel({ onImportFile, onChanged, renderDocument }) {
  const [state, setState] = N.useState(null);
  const [devices, setDevices] = N.useState([]);
  const [selected, setSelected] = N.useState("");
  const [message, setMessage] = N.useState("");
  const [error, setError] = N.useState("");
  const [loading, setLoading] = N.useState(false);
  const [sending, setSending] = N.useState(false);
  const [documentId, setDocumentId] = N.useState(null);
  const [connection, setConnection] = N.useState(null);
  const [probing, setProbing] = N.useState(false);
  const [capturedUrl, setCapturedUrl] = N.useState("");
  const [duplicate, setDuplicate] = N.useState(false);
  const [commandBusy, setCommandBusy] = N.useState(false);
  const [printers, setPrinters] = N.useState(null);
  const [printerSaving, setPrinterSaving] = N.useState(false);
  const [printerError, setPrinterError] = N.useState("");
  const [printerRefreshing, setPrinterRefreshing] = N.useState(false);
  const requests = N.useRef({ sequence: 0, pending: false, running: false, approving: false });
  const scannerDiscovery = N.useRef({ pending: false, sequence: 0 });
  const printerDiscovery = N.useRef({ pending: false, saving: false, sequence: 0 });
  const captured = N.useRef("");
  N.useEffect(() => () => {
    if (captured.current) URL.revokeObjectURL(captured.current);
  }, []);
  const refreshDevices = async (force = false) => {
    const discovery = scannerDiscovery.current;
    if (discovery.pending || requests.current.pending || requests.current.running) return;
    discovery.pending = true;
    const sequence = ++discovery.sequence;
    setLoading(true);
    try {
      const response = await fetch("/api/v1/scanner/devices" + (force ? "?refresh=true" : ""), { cache: "no-store" });
      if (!response.ok) throw Error("D\xE9tection des scanners indisponible.");
      const data = await response.json();
      if (sequence !== discovery.sequence) return;
      setDevices(data.devices || []);
      setMessage(data.message || "");
      setSelected((previous) => data.devices?.some((d) => d.id === previous) ? previous : data.default_device_id || "");
    } catch {
      if (sequence === discovery.sequence) setMessage("D\xE9tection des scanners indisponible.");
    } finally {
      discovery.pending = false;
      setLoading(false);
    }
  };
  const refreshPrinters = async (force = false) => {
    const discovery = printerDiscovery.current;
    if (discovery.pending || discovery.saving) return;
    discovery.pending = true;
    const sequence = ++discovery.sequence;
    setPrinterRefreshing(true);
    try {
      const response = await fetch("/api/v1/printers" + (force ? "?refresh=true" : ""), { cache: "no-store" });
      if (!response.ok) throw Error();
      const inventory = await response.json();
      if (sequence !== discovery.sequence) return;
      setPrinters(inventory);
      setPrinterError("");
    } catch {
      if (sequence === discovery.sequence) {
        setPrinters((previous) => previous ? { ...previous, detected: false } : null);
        setPrinterError("D\xE9tection des imprimantes indisponible.");
      }
    } finally {
      discovery.pending = false;
      setPrinterRefreshing(false);
    }
  };
  const choosePrinter = async (device) => {
    const discovery = printerDiscovery.current;
    if (discovery.saving) return;
    discovery.saving = true;
    ++discovery.sequence;
    setPrinterSaving(true);
    setPrinterError("");
    try {
      const response = await fetch("/api/v1/printers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device: device || null })
      });
      const inventory = await response.json();
      if (!response.ok) throw Error(inventory.detail || "La s\xE9lection de l\u2019imprimante a \xE9chou\xE9.");
      setPrinters(inventory);
    } catch (e) {
      setPrinterError(e instanceof Error ? e.message : "La s\xE9lection de l\u2019imprimante a \xE9chou\xE9.");
    } finally {
      discovery.saving = false;
      setPrinterSaving(false);
    }
  };
  N.useEffect(() => {
    let active = true;
    let polling = false;
    const poll = async () => {
      if (polling || requests.current.pending) return;
      polling = true;
      const sequence = ++requests.current.sequence;
      try {
        const response = await fetch("/api/v1/scanner", { cache: "no-store" });
        if (!response.ok) throw Error("Le scanner est indisponible.");
        const next = await response.json();
        if (active && sequence === requests.current.sequence) {
          requests.current.running = next.running;
          setState(next);
        }
      } catch (e) {
        if (active && sequence === requests.current.sequence) setError(String(e));
      } finally {
        polling = false;
      }
    };
    const refreshPeripherals = () => {
      if (!requests.current.approving) void refreshDevices();
      void refreshPrinters();
    };
    void poll();
    void refreshDevices();
    void refreshPrinters();
    const timer = window.setInterval(poll, 1500);
    const peripheralsTimer = window.setInterval(refreshPeripherals, 6e4);
    window.addEventListener("focus", refreshPeripherals);
    return () => {
      active = false;
      ++scannerDiscovery.current.sequence;
      ++printerDiscovery.current.sequence;
      window.clearInterval(timer);
      window.clearInterval(peripheralsTimer);
      window.removeEventListener("focus", refreshPeripherals);
    };
  }, []);
  const command = async (action, device = selected) => {
    if (requests.current.pending) throw Error("Une commande du scanner est d\xE9j\xE0 en cours.");
    requests.current.pending = true;
    setCommandBusy(true);
    const sequence = ++requests.current.sequence;
    try {
      const response = await fetch("/api/v1/scanner", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(action === "reset" ? { action } : { action, device }) });
      const next = await response.json();
      if (!response.ok) throw Error(next.detail || "Num\xE9risation impossible.");
      if (action !== "probe" && sequence === requests.current.sequence) {
        requests.current.running = next.running;
        setState(next);
      }
      return next;
    } finally {
      requests.current.pending = false;
      setCommandBusy(false);
    }
  };
  const testConnection = async () => {
    if (!selected || state?.running || probing) return;
    setProbing(true);
    setConnection(null);
    setError("");
    try {
      setConnection(await command("probe"));
    } catch (e) {
      setError(String(e));
    } finally {
      setProbing(false);
    }
  };
  const approveApi = async () => {
    if (!selected || busy || requests.current.approving) return;
    requests.current.approving = true;
    ++scannerDiscovery.current.sequence;
    setProbing(true);
    setError("");
    try {
      const configure = async (body) => {
        const response = await fetch("/api/v1/scanner/escl", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        const result2 = await response.json();
        if (!response.ok) throw Error(result2.detail || "Configuration API impossible.");
        return result2;
      };
      const certificate = await configure({ action: "certificate", device: selected });
      if (!window.confirm("Approuver ce scanner pour DocPilot sur ce poste ?\n\n" + certificate.subject + "\nSHA256 : " + certificate.sha256 + "\nValide jusqu\u2019au : " + certificate.valid_until + "\n\nLe certificat ne sera pas ajout\xE9 \xE0 Windows. Refusez si ce scanner ne correspond pas \xE0 celui attendu.")) return;
      const result = await configure({ action: "approve", token: certificate.token });
      setSelected(result.device);
      setDevices((previous) => previous.map((device) => device.id === result.device ? { ...device, approved: true } : device));
      await refreshDevices();
      setConnection(null);
      setMessage("Certificat approuv\xE9. Testez la connexion avant de num\xE9riser.");
    } catch (e) {
      setError(String(e));
    } finally {
      requests.current.approving = false;
      setProbing(false);
    }
  };
  const choose = async (device) => {
    if (!device || device === selected) return;
    ++scannerDiscovery.current.sequence;
    setError("");
    try {
      await command("select", device);
      setSelected(device);
    } catch (e) {
      setError(String(e));
    }
  };
  const scan = async () => {
    setError("");
    setConnection(null);
    try {
      await command("scan");
      if (captured.current) URL.revokeObjectURL(captured.current);
      captured.current = "";
      setCapturedUrl("");
    } catch (e) {
      setError(String(e));
    }
  };
  const newInvoice = async () => {
    setError("");
    try {
      await command("reset");
      setDocumentId(null);
      setDuplicate(false);
      if (captured.current) URL.revokeObjectURL(captured.current);
      captured.current = "";
      setCapturedUrl("");
      onChanged();
    } catch (e) {
      setError(String(e));
    }
  };
  const send = async () => {
    setSending(true);
    setError("");
    try {
      const response = await fetch("/api/v1/scanner/pdf", { cache: "no-store" });
      if (!response.ok) throw Error("Le PDF n\u2019est pas disponible.");
      const blob = await response.blob();
      if (captured.current) URL.revokeObjectURL(captured.current);
      captured.current = URL.createObjectURL(blob);
      setCapturedUrl(captured.current);
      const file = new File([blob], `facture-scan-${(/* @__PURE__ */ new Date()).toISOString().slice(0, 10)}.pdf`, { type: "application/pdf" });
      const document = await onImportFile(file);
      if (!Number.isInteger(document.id)) throw Error("Le traitement n\u2019a pas confirm\xE9 la facture.");
      let matches = false;
      try {
        matches = !!JSON.parse(document.confidence?.archive_duplicate?.detail || "{}").matches?.length;
      } catch {
      }
      setDuplicate(document.status === "DUPLICATE" || matches);
      setDocumentId(document.id);
      onChanged();
    } catch (e) {
      setError(String(e));
    } finally {
      setSending(false);
    }
  };
  const busy = state?.running || sending || probing || commandBusy;
  const scanner = devices.find((device) => device.id === selected);
  const scannerMissing = scanner?.detected === false;
  const scannerNeedsApproval = scanner?.backend === "escl" && scanner.approved === false;
  const canUseScanner = !!scanner && !scannerMissing && !scannerNeedsApproval;
  N.useEffect(() => {
    setConnection(null);
  }, [selected, scanner?.address, scanner?.detected, scanner?.approved, scanner?.available]);
  let scannerMessage = message || (loading ? "Recherche des scanners\u2026" : "Choisissez un scanner d\xE9tect\xE9 sur ce poste.");
  if (scannerMissing) {
    scannerMessage = "Le scanner m\xE9moris\xE9 est introuvable. V\xE9rifiez sa connexion ou choisissez un autre scanner d\xE9tect\xE9.";
  } else if (scanner?.available === false && !connection?.available) {
    scannerMessage = "La connexion du scanner n\u2019a pas pu \xEAtre v\xE9rifi\xE9e. Utilisez \xAB Tester la connexion \xBB.";
  }
  const printerPreference = printers?.preferred_device_id || "";
  const printerMissing = printers && printerPreference && !printers.devices.some((device) => device.id === printerPreference);
  const printerMissingLabel = printers?.detected === false ? "statut inconnu" : "non d\xE9tect\xE9e";
  const automaticPrinter = printers?.devices.find((device) => device.id === printers?.selected_device_id);
  const automaticPrinterLabel = "S\xE9lection automatique" + (!printerPreference && automaticPrinter ? ` \xB7 ${automaticPrinter.name}` : "");
  const previewAvailable = !!capturedUrl || !!(state?.preview_available ?? state?.pdf_available);
  const previewUrl = capturedUrl || "/api/v1/scanner/preview?pages=" + state?.pages + "&version=" + (state?.preview_version || 0) + "&session=" + encodeURIComponent(state?.session || "");
  const preview = previewAvailable && (state?.preview_kind === "image" && !capturedUrl ? /* @__PURE__ */ o.jsx("img", { src: previewUrl, alt: "Page re\xE7ue du scanner, pr\xE9paration du PDF", className: "pilot-scanner-image", style: { display: "block", maxWidth: "100%", maxHeight: "min(65vh, 560px)", objectFit: "contain", margin: "16px auto" } }) : /* @__PURE__ */ o.jsx("iframe", { title: "Facture r\xE9ellement num\xE9ris\xE9e", src: previewUrl + "#toolbar=0&navpanes=0&view=Fit", className: "pilot-scanner-preview", style: { display: "block", width: "100%", maxWidth: 720, minHeight: 0, height: "min(65vh, 560px)", margin: "16px auto" } }));
  return /* @__PURE__ */ o.jsxs("section", { className: "pilot-pc-inbox pilot-scanner", children: [
    /* @__PURE__ */ o.jsx("div", { className: "pilot-page-title", children: /* @__PURE__ */ o.jsxs("div", { children: [
      /* @__PURE__ */ o.jsx("span", { className: "pilot-kicker", children: "NUM\xC9RISATION" }),
      /* @__PURE__ */ o.jsx("h1", { children: "Scanner et classer" }),
      /* @__PURE__ */ o.jsx("p", { children: "Num\xE9risez la facture, puis v\xE9rifiez et classez-la ici." })
    ] }) }),
    error && /* @__PURE__ */ o.jsx("div", { className: "pilot-alert error", role: "alert", children: error }),
    documentId !== null ? /* @__PURE__ */ o.jsxs(o.Fragment, { children: [
      duplicate && /* @__PURE__ */ o.jsxs("div", { className: "pilot-alert", role: "status", children: [
        /* @__PURE__ */ o.jsx("strong", { children: "Document num\xE9ris\xE9 \xB7 doublon d\xE9tect\xE9" }),
        /* @__PURE__ */ o.jsx("p", { children: "L\u2019aper\xE7u ci-dessous montre la page re\xE7ue du scanner. Consultez le r\xE9sultat pour v\xE9rifier le doublon ou retirer cette entr\xE9e de DocPilot." })
      ] }),
      /* @__PURE__ */ o.jsx("div", { className: "pilot-pc-actions", children: /* @__PURE__ */ o.jsx("button", { className: "pilot-secondary", disabled: busy, onClick: newInvoice, children: duplicate ? "Retirer cet aper\xE7u \xB7 scanner la suivante" : "Scanner la facture suivante" }) }),
      previewAvailable && /* @__PURE__ */ o.jsxs("details", { className: "pilot-scanner-evidence", open: duplicate, children: [
        /* @__PURE__ */ o.jsx("summary", { children: "Aper\xE7u de la num\xE9risation re\xE7ue" }),
        preview
      ] }),
      renderDocument(documentId, newInvoice)
    ] }) : /* @__PURE__ */ o.jsxs(o.Fragment, { children: [
      /* @__PURE__ */ o.jsxs("div", { className: "pilot-scanner-controls", children: [
        /* @__PURE__ */ o.jsxs("label", { htmlFor: "scanner-device", children: [
          "Scanner \xE0 utiliser",
          /* @__PURE__ */ o.jsxs("select", { id: "scanner-device", value: selected, "aria-describedby": "scanner-detection-status", disabled: busy || !devices.length, onChange: (e) => choose(e.target.value), children: [
            /* @__PURE__ */ o.jsx("option", { value: "", disabled: true, children: loading ? "Recherche\u2026" : "Choisir un scanner" }),
            devices.map((device) => /* @__PURE__ */ o.jsx("option", { value: device.id, disabled: device.detected === false, children: device.label || device.name }, device.id))
          ] })
        ] }),
        /* @__PURE__ */ o.jsx("button", { className: "pilot-secondary", disabled: loading || busy, onClick: () => refreshDevices(true), children: loading ? "Recherche des scanners\u2026" : "Actualiser les scanners" }),
        /* @__PURE__ */ o.jsx("button", { className: "pilot-secondary", disabled: !canUseScanner || busy, onClick: testConnection, children: probing ? "Test\u2026" : "Tester la connexion" }),
        scanner?.backend === "escl" && !scannerMissing && /* @__PURE__ */ o.jsx("button", { className: "pilot-secondary", disabled: busy, onClick: approveApi, children: scanner.approved ? "R\xE9approuver le scanner API" : "Approuver le scanner API" })
      ] }),
      connection && /* @__PURE__ */ o.jsxs("p", { role: "status", className: connection.available ? "pilot-verified" : "pilot-alert", children: [
        connection.available ? "\u2713 Accessible lors du test" : "Connexion indisponible",
        " \u2014 ",
        connection.message
      ] }),
      /* @__PURE__ */ o.jsx("p", { id: "scanner-detection-status", className: "pilot-scanner-hint", role: "status", children: scannerMessage }),
      /* @__PURE__ */ o.jsxs("div", { className: "pilot-scanner-controls", children: [
        /* @__PURE__ */ o.jsxs("label", { htmlFor: "printer-device", children: [
          "Imprimante",
          /* @__PURE__ */ o.jsxs("select", { id: "printer-device", value: printerPreference, "aria-describedby": "printer-detection-status", disabled: printerSaving || !printers?.supported || !printers.devices.length && !printerPreference, onChange: (e) => choosePrinter(e.target.value), children: [
            /* @__PURE__ */ o.jsx("option", { value: "", children: !printers && printerRefreshing ? "Recherche\u2026" : automaticPrinterLabel }),
            printerMissing && /* @__PURE__ */ o.jsx("option", { value: printerPreference, disabled: true, children: `${printers.preferred_device_name || "Imprimante m\xE9moris\xE9e"} \xB7 ${printerMissingLabel}` }),
            printers?.devices.map((device) => /* @__PURE__ */ o.jsxs("option", { value: device.id, children: [
              device.label || device.name,
              device.windows_default ? " \xB7 d\xE9faut Windows" : "",
              device.offline ? " \xB7 hors ligne" : ""
            ] }, device.id))
          ] })
        ] }),
        /* @__PURE__ */ o.jsx("button", { className: "pilot-secondary", disabled: printerRefreshing || printerSaving || printers?.supported === false, onClick: () => refreshPrinters(true), children: printerRefreshing ? "Recherche des imprimantes\u2026" : "Actualiser les imprimantes" })
      ] }),
      /* @__PURE__ */ o.jsx("p", { id: "printer-detection-status", className: "pilot-scanner-hint", role: "status", children: printerError || printers?.message || "Recherche des imprimantes Windows\u2026" }),
      /* @__PURE__ */ o.jsxs("div", { className: "pilot-pc-status", role: "status", children: [
        /* @__PURE__ */ o.jsx("strong", { children: sending ? "Analyse de la facture\u2026" : state?.message || "Chargement\u2026" }),
        (state?.running || sending) && /* @__PURE__ */ o.jsx("progress", { "aria-label": sending ? "Analyse en cours" : "Num\xE9risation en cours" }),
        !!state?.pages && /* @__PURE__ */ o.jsxs("span", { children: [
          state.pages,
          " page(s)"
        ] })
      ] }),
      /* @__PURE__ */ o.jsxs("div", { className: "pilot-pc-actions", children: [
        /* @__PURE__ */ o.jsx("button", { className: "pilot-primary", disabled: !state?.supported || !canUseScanner || busy, onClick: scan, children: state?.running ? "Num\xE9risation\u2026" : state?.pages ? "Ajouter une page" : "Num\xE9riser la facture" }),
        state?.pdf_available && /* @__PURE__ */ o.jsx("button", { className: "pilot-primary", disabled: busy, onClick: send, children: sending ? "Analyse\u2026" : "Analyser et classer ici" }),
        previewAvailable && /* @__PURE__ */ o.jsx("button", { className: "pilot-secondary", disabled: busy, onClick: newInvoice, children: "Retirer l\u2019aper\xE7u \xB7 nouvelle facture" })
      ] }),
      preview,
      /* @__PURE__ */ o.jsx("p", { className: "pilot-scanner-hint", children: "L\u2019aper\xE7u appara\xEEt d\xE8s r\xE9ception de la page et reste visible pendant l\u2019ajout des suivantes. La d\xE9tection des doublons commence avec \xAB Analyser et classer ici \xBB. Retirer l\u2019aper\xE7u ne supprime aucun fichier du PC ou du NAS." })
    ] })
  ] });
}
