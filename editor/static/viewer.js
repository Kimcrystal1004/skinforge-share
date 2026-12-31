// 스킨을 WebGL 로 그린다. 상자 모양은 서버(skin.py)가 준 것을 그대로 쓴다.
const VS = `attribute vec3 p; attribute vec2 t; attribute vec4 r; uniform mat4 m; varying vec2 uv; varying vec4 lim;
void main(){ uv = t; lim = r; gl_Position = m * vec4(p, 1.0); }`;
const FS = `precision highp float; varying vec2 uv; varying vec4 lim; uniform sampler2D s;
// 모서리에서 옆 면의 색이 새어 나오지 않게 자기 면 안으로 가둔다
void main(){ vec4 c = texture2D(s, clamp(uv, lim.xy, lim.zw)); if (c.a < 0.5) discard; gl_FragColor = vec4(c.rgb, 1.0); }`;

// 좌우 회전, 위아래 회전, 자세. launcher 두 개는 마크 런처 화면에서 잰 값이다
const ANGLES = {
  launcher: [0.4692, 0.2869, 'launcher'], launcher_back: [-2.375, 0.6614, 'launcher_back'],
  front: [0, 0, 'stand'], back: [Math.PI, 0, 'stand'], side: [Math.PI / 2, 0, 'stand'], top: [0.45, 1.1, 'stand'],
};

export class Viewer {
  constructor(canvas, quads) {
    this.canvas = canvas;
    this.model = 'slim';
    this.overlay = true;
    [this.yaw, this.pitch, this.pose] = ANGLES.launcher;
    this.zoom = 1;
    const gl = this.gl = canvas.getContext('webgl', { antialias: true, preserveDrawingBuffer: true });
    if (!gl) throw new Error('이 브라우저에서는 3D 미리보기를 쓸 수 없어요.');
    const prog = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, FS]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      gl.attachShader(prog, s);
    }
    gl.linkProgram(prog);
    gl.useProgram(prog);
    this.uniform = gl.getUniformLocation(prog, 'm');
    this.meshes = Object.fromEntries(Object.entries(quads).map(([k, q]) => [k, this.mesh(q)]));
    this.attrs = [gl.getAttribLocation(prog, 'p'), gl.getAttribLocation(prog, 't'), gl.getAttribLocation(prog, 'r')];
    this.attrs.forEach(a => gl.enableVertexAttribArray(a));
    gl.enable(gl.DEPTH_TEST);
    this.texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, this.texture);
    for (const f of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, f, gl.NEAREST);
    for (const w of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, w, gl.CLAMP_TO_EDGE);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    this.controls();
    new ResizeObserver(() => this.draw()).observe(canvas);
  }

  mesh(quads) {
    const gl = this.gl, base = [], over = [];
    for (const [o, a, b, [x, y, w, h], isOver] of quads) {
      const at = (s, t) => [
        o[0] + a[0] * s + b[0] * t, o[1] + a[1] * s + b[1] * t - 16, o[2] + a[2] * s + b[2] * t,
        (x + w * s) / 64, (y + h * t) / 64,
        (x + 0.1) / 64, (y + 0.1) / 64, (x + w - 0.1) / 64, (y + h - 0.1) / 64];
      const [p, q, r, s] = [at(0, 0), at(1, 0), at(0, 1), at(1, 1)];
      (isOver ? over : base).push(...p, ...q, ...r, ...r, ...q, ...s);
    }
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([...base, ...over]), gl.STATIC_DRAW);
    return { buffer, base: base.length / 9, all: (base.length + over.length) / 9 };
  }

  async show(url) {
    const img = new Image();
    img.src = url;
    const ticket = this.ticket = {};
    await img.decode();
    if (ticket !== this.ticket) return;       // 그 사이 다른 버전을 골랐다
    const gl = this.gl;
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
    this.ready = true;
    this.draw();
  }

  look(name) {
    [this.yaw, this.pitch, this.pose] = ANGLES[name];
    this.zoom = 1;
    this.draw();
  }

  controls() {
    const c = this.canvas, points = new Map();
    let pinch = 0;
    const turn = (dx, dy) => {
      this.yaw += dx;
      this.pitch = Math.max(-1.5, Math.min(1.5, this.pitch + dy));
      this.draw();
    };
    const scale = k => { this.zoom = Math.max(0.6, Math.min(5, this.zoom * k)); this.draw(); };
    const spread = () => { const [a, b] = [...points.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
    c.addEventListener('pointerdown', e => {
      c.setPointerCapture(e.pointerId);
      points.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (points.size === 2) pinch = spread();
    });
    c.addEventListener('pointermove', e => {
      const p = points.get(e.pointerId);
      if (!p) return;
      const dx = e.clientX - p.x, dy = e.clientY - p.y;
      p.x = e.clientX; p.y = e.clientY;
      if (points.size === 2) { const d = spread(); scale(d / pinch); pinch = d; }
      else turn(dx * 0.01, dy * 0.01);
    });
    for (const t of ['pointerup', 'pointercancel']) c.addEventListener(t, e => points.delete(e.pointerId));
    c.addEventListener('wheel', e => { e.preventDefault(); scale(Math.exp(-e.deltaY * 0.0012)); }, { passive: false });
    c.addEventListener('keydown', e => {
      const k = { ArrowLeft: [-0.15, 0], ArrowRight: [0.15, 0], ArrowUp: [0, -0.15], ArrowDown: [0, 0.15] }[e.key];
      if (k) { e.preventDefault(); turn(...k); }
      else if (e.key === '+' || e.key === '=') scale(1.15);
      else if (e.key === '-') scale(1 / 1.15);
    });
  }

  draw() {
    if (this.queued) return;
    this.queued = true;
    requestAnimationFrame(() => { this.queued = false; this.paint(); });
  }

  paint() {
    const { gl, canvas: c } = this, r = window.devicePixelRatio || 1;
    const w = Math.round(c.clientWidth * r), h = Math.round(c.clientHeight * r);
    if (!w || !h) return;
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (!this.ready) return;
    // 회전(세로축 -> 가로축) 뒤 원근 투영
    const cy = Math.cos(this.yaw), sy = Math.sin(this.yaw), cx = Math.cos(this.pitch), sx = Math.sin(this.pitch);
    const rot = [[cy, 0, sy], [sx * sy, cx, -sx * cy], [-cx * sy, sx, cx * cy]];
    const dist = 80, near = 20, far = 150;
    const f = dist / 21 * this.zoom * Math.min(1, w / h / 0.6), fx = f * h / w;
    const lift = this.zoom > 1 ? -Math.min(1, (this.zoom - 1) / 1.5) * 10 : 0;   // 확대하면 얼굴 쪽으로
    const A = -(far + near) / (far - near), B = -2 * far * near / (far - near);
    const m = new Float32Array(16);
    for (let i = 0; i < 3; i++) {
      m[i * 4] = fx * rot[0][i];
      m[i * 4 + 1] = f * rot[1][i];
      m[i * 4 + 2] = A * rot[2][i];
      m[i * 4 + 3] = -rot[2][i];
    }
    m[13] = f * lift;
    m[14] = -A * dist + B;
    m[15] = dist;
    gl.uniformMatrix4fv(this.uniform, false, m);
    const mesh = this.meshes[`${this.model}/${this.pose}`];
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.buffer);
    gl.vertexAttribPointer(this.attrs[0], 3, gl.FLOAT, false, 36, 0);
    gl.vertexAttribPointer(this.attrs[1], 2, gl.FLOAT, false, 36, 12);
    gl.vertexAttribPointer(this.attrs[2], 4, gl.FLOAT, false, 36, 20);
    gl.drawArrays(gl.TRIANGLES, 0, this.overlay ? mesh.all : mesh.base);
  }
}
