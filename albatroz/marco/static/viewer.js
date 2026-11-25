"use strict";
// A 360º viewer for equirectangular panoramas: one full-screen triangle, the projection done per pixel in WebGL2.
// Angles follow views.py: yaw 0 is the image centre, positive to the right; pitch 0 is the horizon, positive up.
class Viewer {
  constructor(root, canvas, onChange) {
    this.root = root; this.canvas = canvas; this.onChange = onChange;
    this.yaw = 0; this.pitch = 0; this.fov = 90; this.ready = false;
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
      if (e.target.closest("button")) return;
      last = [e.clientX, e.clientY]; this.root.setPointerCapture(e.pointerId); this.root.classList.add("drag");
    });
    this.root.addEventListener("pointermove", (e) => {
      if (!last) return;
      const k = this.fov / this.canvas.clientWidth;
      this.look(this.yaw - (e.clientX - last[0]) * k, this.pitch + (e.clientY - last[1]) * k);
      last = [e.clientX, e.clientY];
    });
    const up = () => { last = null; this.root.classList.remove("drag"); };
    this.root.addEventListener("pointerup", up); this.root.addEventListener("pointercancel", up);
    this.root.addEventListener("wheel", (e) => { e.preventDefault(); this.look(this.yaw, this.pitch, this.fov * Math.exp(e.deltaY * 0.0015)); }, { passive: false });
  }
}
