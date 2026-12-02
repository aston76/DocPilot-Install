  const transport = window.fetch.bind(window);
  const disconnected = new Map();
  window.fetch = async function(input, options) {
    const target = new URL(typeof input === "string" || input instanceof URL ? input : input.url, location.href);
    if (target.origin !== location.origin || !target.pathname.startsWith("/api/v1/") || target.pathname.startsWith("/api/v1/support/")) return transport(input,options);
    const headers = new Headers(options?.headers ?? input?.headers);
    const id = docPilotContext.makeId();
    headers.set("X-DocPilot-Operation",id);
    const pollKey = target.pathname;
    try {
      const response = await transport(input,{...options,headers});
      disconnected.delete(pollKey);
      if (docPilotContext.from(response)) {
        const json = response.json.bind(response);
        response.json = async () => docPilotContext.bind(await json(),response);
      }
      return response;
    } catch (error) {
      if (error?.name === "AbortError" && (options?.signal || input?.signal)?.reason?.name === "AbortError") throw error;
      const scan = pollKey.includes("/scanner"), archive = /\/archive|\/storage|\/workspace/.test(pollKey);
      const payload = {event:scan?"scan.error":archive?"archive.error":"ui.error",source:scan?"scanner":"browser",stage:scan?"scan":archive?"archive":"interface",code:"network_error"};
      const method = String(options?.method || input?.method || "GET").toUpperCase();
      let item = method === "GET" ? disconnected.get(pollKey) : null;
      if (!item) {
        item = docPilotContext.record(payload,id,true);
        if (method === "GET") disconnected.set(pollKey,item);
      }
      docPilotContext.bind(error,item);
      if (error && typeof error === "object" && Object.isExtensible(error)) error.supportReported = true;
      throw error;
    }
  };
