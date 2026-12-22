/** The assistant's living core: one draw call of points, each on its own spring, simulated on the graphics chip (WebGL2
 *  transform feedback, no library). A new shape only changes where the springs pull, so an interruption bends the
 *  movement and never cuts it. The page's own thread uploads targets when the state changes and does nothing else. */

const NOISE = `
vec3 hash(vec3 p){p=vec3(dot(p,vec3(127.1,311.7,74.7)),dot(p,vec3(269.5,183.3,246.1)),dot(p,vec3(113.5,271.9,124.6)));
  return fract(sin(p)*43758.5453)*2.-1.;}
vec3 drift(vec3 p){vec3 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
  return mix(mix(mix(hash(i),hash(i+vec3(1,0,0)),f.x),mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),
    mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),mix(hash(i+vec3(0,1,1)),hash(i+vec3(1,1,1)),f.x),f.y),f.z);}`;

// One step of every spring. Turning, breathing and the voice move the target; the spring makes it look alive.
const STEP = `#version 300 es
precision highp float;
in vec3 aPos;in vec3 aVel;in vec4 aTo;in float aSeed;
out vec3 vPos;out vec3 vVel;
uniform float uT,uDt,uSpin,uStir,uMic,uVoice,uR,uTight;
${NOISE}
void main(){
  vec3 to=aTo.xyz;
  float c=cos(uSpin),s=sin(uSpin);
  to.xz=mat2(c,s,-s,c)*to.xz;
  float d=length(to);
  vec3 out1=to/max(d,1.);
  float ang=atan(to.y,to.x);
  to+=out1*uMic*uR*.34*(.35+drift(out1*2.6+vec3(0,uT*1.7,0)).x);
  to+=out1*uVoice*uR*.3*step(uR*1.3,d)*(sin(ang*9.+uT*7.)*.6+sin(ang*23.-uT*11.)*.4);
  to+=drift(to*.011+uT*.22)*uStir;
  float k=uTight*(.45+aSeed*1.1);
  vec3 acc=(to-aPos)*k-aVel*1.75*sqrt(k);
  acc+=drift(aPos*.006+uT*.35)*min(length(to-aPos),260.)*uTight*.42;
  vVel=aVel+acc*uDt;
  vPos=aPos+vVel*uDt;
}`;

const DRAW = `#version 300 es
precision highp float;
in vec3 aPos;in vec3 aVel;in vec4 aTo;in float aSeed;
uniform vec2 uHalf;uniform float uPx,uT,uR,uPoint,uHaze;uniform vec3 uTint,uHot;uniform float uLit[8];uniform float uWork;
out vec3 vCol;
void main(){
  float p=900./(900.+aPos.z);
  gl_Position=vec4(aPos.x*p/uHalf.x,-aPos.y*p/uHalf.y,0,1);
  float b=aTo.w,own=0.;
  if(b>=2.){int a=int(b-1.5);own=uLit[a];b=mix(.34,.16,uWork)+own*.85;}
  float fast=min(length(aVel)/900.,1.);
  float near=clamp(.62-aPos.z/(uR*2.6),.18,1.);
  float tw=.86+.14*sin(uT*(1.+aSeed*2.)+aSeed*40.);
  vCol=mix(uTint,uHot,clamp(b*b*.55+fast*.5+own*.35,0.,1.))*(b*near*tw+fast*.22);
  gl_PointSize=max(1.5,uPoint*uPx*p*(.75+b*.7+own*.5));
  if(uHaze>0.){vCol*=uHaze;gl_PointSize*=16.;}
}`;

const DOT = `#version 300 es
precision mediump float;
in vec3 vCol;out vec4 o;
void main(){vec2 q=gl_PointCoord*2.-1.;float d=dot(q,q);if(d>1.)discard;
  float a=exp(-d*7.)+.16*(1.-d)*(1.-d);o=vec4(vCol*a,1);}`;

export type CoreState = "idle" | "listening" | "thinking" | "speaking" | "offline";
export type Look = { tint: [number, number, number]; hot: [number, number, number] };
/** What moves a frame: loudness of the room and of the voice (0..1), and how lit each part of the mind is. */
export type Live = { mic: number; voice: number; lit: number[] };

const FULL = 40000, PHONE = 14000, LEAST = 6000;

function program(gl: WebGL2RenderingContext, vs: string, fs: string, feedback?: string[]): WebGLProgram {
  const prog = gl.createProgram()!;
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]] as const) {
    const sh = gl.createShader(type)!;
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    gl.attachShader(prog, sh);
    gl.deleteShader(sh);
  }
  ["aPos", "aVel", "aTo", "aSeed"].forEach((a, i) => gl.bindAttribLocation(prog, i, a));
  if (feedback) gl.transformFeedbackVaryings(prog, feedback, gl.INTERLEAVED_ATTRIBS);
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog) || "shader");
  return prog;
}

export class Core {
  readonly count = FULL;
  private most = Math.min(innerWidth, innerHeight) < 600 ? PHONE : FULL; // a small screen needs fewer, and its battery less work
  private live = this.most; // how many are drawn: a slow screen gets fewer, never a slower assistant
  private gl: WebGL2RenderingContext;
  private step: WebGLProgram;
  private draw: WebGLProgram;
  private vaos: WebGLVertexArrayObject[] = [];
  private bodies: WebGLBuffer[] = [];
  private target: WebGLBuffer;
  private seeds: WebGLBuffer;
  private tf: WebGLTransformFeedback;
  private at = new Map<string, WebGLUniformLocation | null>();
  private side = 0;
  private spin = 0;
  private lit = new Float32Array(8);
  private mic = 0;
  private voice = 0;
  private slow = 0;
  private frames = 0;
  private px = 1;
  private half: [number, number] = [1, 1];

  /** Throws when the browser can't do it; the caller keeps the drawn face then. */
  constructor(private canvas: HTMLCanvasElement, ink: [number, number, number]) {
    const gl = canvas.getContext("webgl2", { alpha: false, antialias: false, depth: false, powerPreference: "low-power" });
    if (!gl) throw new Error("no webgl2");
    this.gl = gl;
    this.step = program(gl, STEP, "#version 300 es\nprecision lowp float;out vec4 o;void main(){o=vec4(0);}", ["vPos", "vVel"]);
    this.draw = program(gl, DRAW, DOT);
    for (const [name, prog] of [["s", this.step], ["d", this.draw]] as const) {
      const n = gl.getProgramParameter(prog, gl.ACTIVE_UNIFORMS) as number;
      for (let i = 0; i < n; i++) {
        const u = gl.getActiveUniform(prog, i)!.name;
        this.at.set(name + u.replace("[0]", ""), gl.getUniformLocation(prog, u));
      }
    }
    this.target = gl.createBuffer()!;
    this.seeds = gl.createBuffer()!;
    this.tf = gl.createTransformFeedback()!;
    gl.bindBuffer(gl.ARRAY_BUFFER, this.target);
    gl.bufferData(gl.ARRAY_BUFFER, FULL * 16, gl.DYNAMIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.seeds);
    gl.bufferData(gl.ARRAY_BUFFER, Float32Array.from({ length: FULL }, () => Math.random()), gl.STATIC_DRAW);
    for (let i = 0; i < 2; i++) {
      const vao = gl.createVertexArray()!, body = gl.createBuffer()!;
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, body);
      gl.bufferData(gl.ARRAY_BUFFER, FULL * 24, gl.DYNAMIC_COPY);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0);
      gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.target);
      gl.vertexAttribPointer(2, 4, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.seeds);
      gl.vertexAttribPointer(3, 1, gl.FLOAT, false, 0, 0);
      for (let a = 0; a < 4; a++) gl.enableVertexAttribArray(a);
      this.vaos.push(vao);
      this.bodies.push(body);
    }
    gl.bindVertexArray(null);
    gl.clearColor(ink[0], ink[1], ink[2], 1);
    gl.blendFunc(gl.ONE, gl.ONE);
  }

  size(w: number, h: number): void {
    this.px = Math.min(devicePixelRatio || 1, this.most < FULL ? 1.5 : 2);
    this.half = [w / 2, h / 2];
    this.canvas.width = Math.round(w * this.px);
    this.canvas.height = Math.round(h * this.px);
  }

  /** Put every point somewhere at once, at rest: only for the first frame. */
  place(points: Float32Array): void {
    const gl = this.gl, body = new Float32Array(FULL * 6);
    for (let i = 0; i < FULL; i++) body.set(points.subarray(i * 4, i * 4 + 3), i * 6);
    for (const b of this.bodies) {
      gl.bindBuffer(gl.ARRAY_BUFFER, b);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, body);
    }
    this.gather(points);
  }

  /** Pull every point toward a new shape. */
  gather(points: Float32Array): void {
    this.gl.bindBuffer(this.gl.ARRAY_BUFFER, this.target);
    this.gl.bufferSubData(this.gl.ARRAY_BUFFER, 0, points);
  }

  /** One frame. `turn`: a hollow shape goes round, the face sways, letters stay facing the room. */
  frame(t: number, dt: number, o: { live: Live; look: Look; radius: number; turn: "round" | "sway" | "flat"; tight: number; stir: number }): void {
    const gl = this.gl, u = (k: string) => this.at.get(k) ?? null;
    this.watch(dt);
    const step = Math.min(dt, 1 / 30);
    const ease = (now: number, to: number, k: number) => now + (to - now) * (1 - Math.exp(-k * step));
    this.mic = ease(this.mic, o.live.mic, 14);
    this.voice = ease(this.voice, o.live.voice, 18);
    let work = 0;
    for (let i = 0; i < 8; i++) { this.lit[i] = ease(this.lit[i], o.live.lit[i] ?? 0, 7); work = Math.max(work, this.lit[i]); }
    // letters settle square to the room by the short way round; everything else keeps moving
    if (o.turn === "round") this.spin = (this.spin + step * 0.24) % (Math.PI * 2);
    else this.spin = ease(this.spin > Math.PI ? this.spin - Math.PI * 2 : this.spin, o.turn === "sway" ? Math.sin(t * 0.55) * 0.5 : 0, 5);

    gl.useProgram(this.step);
    gl.uniform1f(u("suT"), t);
    gl.uniform1f(u("suDt"), step);
    gl.uniform1f(u("suSpin"), this.spin);
    gl.uniform1f(u("suStir"), o.stir);
    gl.uniform1f(u("suMic"), this.mic);
    gl.uniform1f(u("suVoice"), this.voice);
    gl.uniform1f(u("suR"), o.radius);
    gl.uniform1f(u("suTight"), o.tight);
    gl.bindVertexArray(this.vaos[this.side]);
    gl.bindBuffer(gl.ARRAY_BUFFER, null);
    gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, this.tf);
    gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, 0, this.bodies[1 - this.side]);
    gl.enable(gl.RASTERIZER_DISCARD);
    gl.beginTransformFeedback(gl.POINTS);
    gl.drawArrays(gl.POINTS, 0, this.live);
    gl.endTransformFeedback();
    gl.disable(gl.RASTERIZER_DISCARD);
    gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, 0, null);
    gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, null);
    this.side = 1 - this.side;

    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND);
    gl.useProgram(this.draw);
    gl.uniform2f(u("duHalf"), this.half[0], this.half[1]);
    gl.uniform1f(u("duPx"), this.px);
    gl.uniform1f(u("duT"), t);
    gl.uniform1f(u("duR"), o.radius);
    // the same light from fewer, larger points when the screen is slow; bigger screens get bigger points
    gl.uniform1f(u("duPoint"), (2.1 + o.radius / 260) * Math.sqrt(this.most / this.live) ** 0.6);
    gl.uniform3fv(u("duTint"), o.look.tint);
    gl.uniform3fv(u("duHot"), o.look.hot);
    gl.uniform1fv(u("duLit"), this.lit);
    gl.uniform1f(u("duWork"), work);
    gl.bindVertexArray(this.vaos[this.side]);
    gl.uniform1f(u("duHaze"), 0.03); // a few of the same points, large and faint: the light it gives off
    gl.drawArrays(gl.POINTS, 0, this.live >> 4);
    gl.uniform1f(u("duHaze"), 0);
    gl.drawArrays(gl.POINTS, 0, this.live);
    gl.disable(gl.BLEND);
    gl.bindVertexArray(null);
  }

  /** Half the points when half a second of frames runs slow (under about 45 a second), down to a floor. */
  private watch(dt: number): void {
    this.frames++;
    if (dt > 1 / 45) this.slow++;
    if (this.frames < 30) return;
    if (this.slow > 18 && this.live > LEAST) this.live = Math.max(LEAST, Math.round(this.live * 0.6));
    this.frames = this.slow = 0;
  }

  get drawn(): number { return this.live; }

  free(): void {
    const gl = this.gl;
    this.vaos.forEach((v) => gl.deleteVertexArray(v));
    [...this.bodies, this.target, this.seeds].forEach((b) => gl.deleteBuffer(b));
    gl.deleteTransformFeedback(this.tf);
    gl.deleteProgram(this.step);
    gl.deleteProgram(this.draw);
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  }
}
