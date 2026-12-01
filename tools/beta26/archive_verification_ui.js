function ArchiveVerificationErrors({state}) {
  if (state?.running) return null;
  const examples = Array.isArray(state?.scan_error_examples) ? state.scan_error_examples.filter(item => typeof item === "string") : [];
  if (!examples.length) return null;
  const total = Number(state.scan_errors) || examples.length;
  return o.jsxs("details", {children: [
    o.jsx("summary", {children: `Détail des erreurs du dernier scan (${examples.length} sur ${total})`}),
    o.jsx("ul", {children: examples.map((item, index) => o.jsx("li", {children: item}, index))}),
    examples.some(item => /uniquement en ligne/i.test(item)) && o.jsx("p", {
      children: "Dans l’Explorateur Windows, épinglez une copie locale des fichiers disponibles uniquement en ligne, puis relancez le scan après leur synchronisation."
    }),
    examples.some(item => /\b(?:winerror|errno) (?:5|13|32)\b|refus[ée]|verrouill|utilis[ée] par/i.test(item)) && o.jsx("p", {
      children: "Vérifiez les droits de lecture et fermez les applications qui utilisent les fichiers indiqués."
    })
  ]});
}

function DocumentArchiveScan({docId, onChecked}) {
  const [state, setState] = N.useState(null);
  const [error, setError] = N.useState("");
  const [sending, setSending] = N.useState(false);
  const current = N.useRef(null);
  const checked = N.useRef(onChecked);
  checked.current = onChecked;
  const url = `/api/v1/documents/${docId}/archive-verification`;

  N.useEffect(() => {
    const session = {active: true, timer: null};
    current.current = session;
    setState(null);
    setError("");
    setSending(false);
    session.load = async (restart = false, observedScan = false) => {
      try {
        const result = await V(url, restart ? {method: "POST"} : undefined);
        if (!session.active) return;
        setState(result);
        if (result.running) {
          session.timer = window.setTimeout(() => session.load(false, true), 2500);
        } else if (restart || observedScan || result.verification_complete) {
          await checked.current();
        }
      } catch (problem) {
        if (session.active) {
          setError(problem.message || String(problem));
          setState(previous => previous ? {...previous, running: false} : previous);
        }
      } finally {
        if (restart && session.active) {
          session.sending = false;
          setSending(false);
        }
      }
    };
    void session.load();
    return () => {
      session.active = false;
      window.clearTimeout(session.timer);
    };
  }, [docId]);

  function restart() {
    const session = current.current;
    if (!session?.active || session.sending || state?.running || (!state && !error)) return;
    session.sending = true;
    setSending(true);
    setError("");
    void session.load(true);
  }

  return o.jsxs("div", {children: [
    o.jsx(ArchiveVerificationErrors, {state}),
    state?.running && o.jsx("p", {role: "status", children: state.total_files == null ? "Recherche des fichiers…" : `${state.processed_files} / ${state.total_files} fichiers parcourus`}),
    error && o.jsx("p", {role: "alert", children: error}),
    o.jsx("button", {
      type: "button", className: "pilot-secondary", onClick: restart,
      disabled: sending || !!state?.running || (!state && !error),
      children: sending || state?.running ? "Scan de l’archive en cours…" : "Relancer le scan de l’archive"
    })
  ]});
}
