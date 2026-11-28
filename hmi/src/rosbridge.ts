// Minimal rosbridge v2 client: subscribe only, auto-reconnect.
// (Avoids roslib, whose Node-oriented dependencies are awkward in a Vite build.)

export type Status = "connecting" | "connected" | "disconnected";

interface Sub {
  topic: string;
  type: string;
  throttleMs: number;
  cb: (msg: any) => void;
}

export class RosBridge {
  private ws: WebSocket | null = null;
  private subs: Sub[] = [];
  private closed = false;
  private retry: number | undefined;

  constructor(
    private url: string,
    private onStatus: (s: Status) => void,
  ) {
    this.open();
  }

  subscribe(topic: string, type: string, cb: (msg: any) => void, throttleMs = 0) {
    const sub = { topic, type, cb, throttleMs };
    this.subs.push(sub);
    if (this.ws?.readyState === WebSocket.OPEN) this.sendSubscribe(sub);
  }

  close() {
    this.closed = true;
    window.clearTimeout(this.retry);
    this.ws?.close();
  }

  private open() {
    this.onStatus("connecting");
    const ws = new WebSocket(this.url);
    this.ws = ws;
    ws.onopen = () => {
      this.onStatus("connected");
      this.subs.forEach((s) => this.sendSubscribe(s));
    };
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.op !== "publish") return;
      for (const s of this.subs) if (s.topic === m.topic) s.cb(m.msg);
    };
    ws.onclose = () => {
      this.onStatus("disconnected");
      if (!this.closed) this.retry = window.setTimeout(() => this.open(), 2000);
    };
  }

  private sendSubscribe(s: Sub) {
    this.ws?.send(
      JSON.stringify({
        op: "subscribe",
        topic: s.topic,
        type: s.type,
        throttle_rate: s.throttleMs,
        queue_length: 1,
      }),
    );
  }
}
