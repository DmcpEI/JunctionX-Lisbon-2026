"use strict";
const ease = (t) => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
// Runs step(k) for k from 0 to 1 over ms (eased); resolves when done, or early when superseded by another tween.
function tween(owner, ms, step) {
  const id = (owner._tween = (owner._tween || 0) + 1);
  return new Promise((resolve) => {
    const t0 = performance.now();
    const frame = (now) => {
      if (owner._tween !== id) return resolve(false);
      const k = Math.min(1, (now - t0) / Math.max(1, ms));
      step(ease(k));
      if (k < 1) requestAnimationFrame(frame); else resolve(true);
    };
    requestAnimationFrame(frame);
  });
}

// A 360º viewer for equirectangular panoramas: one full-screen triangle, the projection done per pixel in WebGL2.
// Angles follow views.py: yaw 0 is the image centre, positive to the right; pitch 0 is the horizon, positive up.
class Viewer {
  constructor(root, canvas, onChange) {
    this.root = root; this.canvas = canvas; this.onChange = onChange;
    this.yaw = 0; this.pitch = 0; this.fov = 90; this.ready = false; this.active = true;
    const gl = this.gl = canvas.getContext("webgl2", { antialias: false });
    if (!gl) throw new Error("WebGL2 is not available");
    const vs = `#version 300 es
      out vec2 uv; void main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); uv = p * 2.0 - 1.0; gl_Position = vec4(uv, 0, 1); }`;
    const fs = `#version 300 es
      precision highp float; in vec2 uv; out vec4 color; uniform sampler2D tex; uniform float yaw, pitch, f, aspect;
      const float PI = 3.141592653589793;
      void main() {
        vec3 d = normalize(vec3(uv.x * f * aspect, uv.y * f, 1.0));
        float cp = cos(pitch), sp = sin(pitch), cy = cos(yaw), sy = sin(yaw);
        d = vec3(d.x, cp * d.y + sp * d.z, -sp * d.y + cp * d.z);
        d = vec3(cy * d.x + sy * d.z, d.y, -sy * d.x + cy * d.z);
        float u = atan(d.x, d.z) / (2.0 * PI) + 0.5, v = 0.5 - asin(clamp(d.y, -1.0, 1.0)) / PI;
        float u2 = fract(u + 0.5);  // continuous where u wraps: pick the smaller derivative, no seam
        vec2 dx = vec2(abs(dFdx(u)) < abs(dFdx(u2)) ? dFdx(u) : dFdx(u2), dFdx(v));
        vec2 dy = vec2(abs(dFdy(u)) < abs(dFdy(u2)) ? dFdy(u) : dFdy(u2), dFdy(v));
        color = textureGrad(tex, vec2(u, v), dx, dy);
      }`;
    const prog = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(prog, s);
    }
    gl.linkProgram(prog); gl.useProgram(prog);
    this.u = Object.fromEntries(["yaw", "pitch", "f", "aspect"].map((n) => [n, gl.getUniformLocation(prog, n)]));
    gl.bindVertexArray(gl.createVertexArray());
    this.tex = gl.createTexture();
    this.drag(); new ResizeObserver(() => this.draw()).observe(root);
  }

  async load(url) {
    this.ready = false; this.draw();
    const img = new Image();
    img.src = url;
    await img.decode();
    if (img.src !== new URL(url, location.href).href) return;
    const gl = this.gl;
    gl.bindTexture(gl.TEXTURE_2D, this.tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, img);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    this.ready = true; this.draw();
  }

  look(yaw, pitch = this.pitch, fov = this.fov) {
    this.yaw = ((yaw + 540) % 360) - 180;
    this.pitch = Math.max(-89, Math.min(89, pitch));
    this.fov = Math.max(10, Math.min(120, fov));
    this.draw();
  }

  // Turns the camera to a yaw/pitch/fov, the short way round.
  animateTo({ yaw, pitch = 0, fov = 60 }, ms = 1000) {
    const y0 = this.yaw, p0 = this.pitch, f0 = this.fov;
    const dy = ((yaw - y0 + 540) % 360) - 180;
    return tween(this, ms, (k) => this.look(y0 + dy * k, p0 + (pitch - p0) * k, f0 + (fov - f0) * k));
  }

  reset(ms = 0) { return ms ? this.animateTo({ yaw: 0, pitch: 0, fov: 90 }, ms) : this.look(0, 0, 90); }

  label() { return `yaw ${Math.round(this.yaw)}° · pitch ${Math.round(this.pitch)}° · fov ${Math.round(this.fov)}°`; }

  at(t) { return "yaw" in t ? this.project(t.yaw, t.pitch) : null; }

  draw() {
    const { gl, canvas } = this;
    const dpr = window.devicePixelRatio || 1;
    const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (!w || !h) return;
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    if (this.ready) {
      const r = Math.PI / 180;
      gl.uniform1f(this.u.yaw, this.yaw * r); gl.uniform1f(this.u.pitch, this.pitch * r);
      gl.uniform1f(this.u.f, Math.tan(this.fov * r / 2)); gl.uniform1f(this.u.aspect, w / h);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    } else { gl.clearColor(0.04, 0.06, 0.07, 1); gl.clear(gl.COLOR_BUFFER_BIT); }
    this.onChange?.(this);
  }

  // Screen position (CSS pixels) of a direction in the panorama, or null when it is behind the camera.
  project(yaw, pitch) {
    const r = Math.PI / 180, w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    let x = Math.cos(pitch * r) * Math.sin(yaw * r), y = Math.sin(pitch * r), z = Math.cos(pitch * r) * Math.cos(yaw * r);
    const cy = Math.cos(this.yaw * r), sy = Math.sin(this.yaw * r), cp = Math.cos(this.pitch * r), sp = Math.sin(this.pitch * r);
    [x, z] = [cy * x - sy * z, sy * x + cy * z];          // undo the yaw
    [y, z] = [cp * y - sp * z, sp * y + cp * z];          // undo the pitch
    if (z <= 0.01) return null;
    const f = Math.tan(this.fov * r / 2);
    return { x: (x / z / (f * w / h) + 1) / 2 * w, y: (1 - y / z / f) / 2 * h };
  }

  drag() {
    let last = null;
    this.root.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button") || !this.active) return;
      last = [e.clientX, e.clientY]; this.root.setPointerCapture(e.pointerId); this.root.classList.add("drag");
    });
    this.root.addEventListener("pointermove", (e) => {
      if (!last || !this.active) return;
      this._tween++;
      const k = this.fov / this.canvas.clientWidth;
      this.look(this.yaw - (e.clientX - last[0]) * k, this.pitch + (e.clientY - last[1]) * k);
      last = [e.clientX, e.clientY];
    });
    const up = () => { last = null; this.root.classList.remove("drag"); };
    this.root.addEventListener("pointerup", up); this.root.addEventListener("pointercancel", up);
    this.root.addEventListener("wheel", (e) => { if (!this.active) return; e.preventDefault(); this._tween++; this.look(this.yaw, this.pitch, this.fov * Math.exp(e.deltaY * 0.0015)); }, { passive: false });
  }
}

// An ordinary photo: pan and zoom on a 2D canvas. The view is a centre (x, y as fractions of the photo) and a zoom
// (1 = the whole photo fits).
class FlatViewer {
  constructor(root, canvas, onChange) {
    this.root = root; this.canvas = canvas; this.onChange = onChange;
    this.x = 0.5; this.y = 0.5; this.zoom = 1; this.img = null; this.ready = false; this.active = false;
    this.ctx = canvas.getContext("2d");
    let last = null;
    root.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button") || !this.active) return;
      last = [e.clientX, e.clientY]; root.setPointerCapture(e.pointerId); root.classList.add("drag");
    });
    root.addEventListener("pointermove", (e) => {
      if (!last || !this.active) return;
      this._tween++;
      const s = this.scale();
      this.look(this.x - (e.clientX - last[0]) / s / this.img.width, this.y - (e.clientY - last[1]) / s / this.img.height);
      last = [e.clientX, e.clientY];
    });
    const up = () => { last = null; root.classList.remove("drag"); };
    root.addEventListener("pointerup", up); root.addEventListener("pointercancel", up);
    root.addEventListener("wheel", (e) => { if (!this.active) return; e.preventDefault(); this._tween++; this.look(this.x, this.y, this.zoom * Math.exp(-e.deltaY * 0.0015)); }, { passive: false });
    new ResizeObserver(() => this.draw()).observe(root);
  }

  async load(url) {
    this.ready = false; this.draw();
    const img = new Image();
    img.src = url;
    await img.decode();
    this.img = img; this.ready = true; this.look(0.5, 0.5, 1);
  }

  fit() { return Math.min(this.canvas.clientWidth / this.img.width, this.canvas.clientHeight / this.img.height); }
  scale() { return this.fit() * this.zoom; }

  look(x = this.x, y = this.y, zoom = this.zoom) {
    this.zoom = Math.max(1, Math.min(40, zoom));
    const s = this.scale();
    const hx = Math.min(0.5, this.canvas.clientWidth / s / this.img.width / 2), hy = Math.min(0.5, this.canvas.clientHeight / s / this.img.height / 2);
    this.x = Math.max(hx, Math.min(1 - hx, x)); this.y = Math.max(hy, Math.min(1 - hy, y));
    this.draw();
  }

  // Zooms to a region: centre (x, y) and a width w, all fractions of the photo.
  animateTo({ x, y, w = 0.3 }, ms = 1000) {
    const x0 = this.x, y0 = this.y, z0 = this.zoom;
    const rw = w * this.img.width, rh = rw * 0.75;  // the region as the toolbox crops it (4:3), fitted inside 80% of the view
    const z1 = Math.max(1, Math.min(40, Math.min(this.canvas.clientWidth * 0.8 / rw, this.canvas.clientHeight * 0.8 / rh) / this.fit()));
    return tween(this, ms, (k) => this.look(x0 + (x - x0) * k, y0 + (y - y0) * k, Math.exp(Math.log(z0) + (Math.log(z1) - Math.log(z0)) * k)));
  }

  reset(ms = 0) { return ms ? this.animateTo({ x: 0.5, y: 0.5, w: 1.25 }, ms).then(() => this.look(0.5, 0.5, 1)) : this.look(0.5, 0.5, 1); }

  label() { return `${Math.round(this.zoom * 100)}%`; }

  // Screen position of a point given as fractions of the photo.
  at(t) {
    if (!("x" in t) || !this.ready) return null;
    const s = this.scale();
    return { x: this.canvas.clientWidth / 2 + (t.x - this.x) * this.img.width * s, y: this.canvas.clientHeight / 2 + (t.y - this.y) * this.img.height * s };
  }

  // Size on screen of a region w wide (fraction of the photo), 4:3.
  span(w) { const s = this.scale(); return { w: w * this.img.width * s, h: w * this.img.width * s * 0.75 }; }

  draw() {
    const { canvas, ctx } = this;
    const dpr = window.devicePixelRatio || 1;
    const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (!w || !h) return;
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = "#0b1012"; ctx.fillRect(0, 0, w, h);
    if (this.ready) {
      const s = this.scale() * dpr;
      ctx.imageSmoothingQuality = "high";
      ctx.setTransform(s, 0, 0, s, w / 2 - this.x * this.img.width * s, h / 2 - this.y * this.img.height * s);
      ctx.drawImage(this.img, 0, 0);
    }
    this.onChange?.(this);
  }
}
