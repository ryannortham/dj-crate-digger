import{a as e}from"./rolldown-runtime-BWaJ3C7D.js";import{i as t,n}from"./react-3ioxnhAZ.js";import{d as r,j as i}from"./index-BINQDPTv.js";import{nt as a}from"./auth-Cjcsr0GS.js";var o=`#version 300 es
precision mediump float;

layout(location = 0) in vec4 a_position;

uniform vec2 u_resolution;
uniform float u_pixelRatio;
uniform float u_imageAspectRatio;
uniform float u_originX;
uniform float u_originY;
uniform float u_worldWidth;
uniform float u_worldHeight;
uniform float u_fit;
uniform float u_scale;
uniform float u_rotation;
uniform float u_offsetX;
uniform float u_offsetY;

out vec2 v_objectUV;
out vec2 v_objectBoxSize;
out vec2 v_responsiveUV;
out vec2 v_responsiveBoxGivenSize;
out vec2 v_patternUV;
out vec2 v_patternBoxSize;
out vec2 v_imageUV;

vec3 getBoxSize(float boxRatio, vec2 givenBoxSize) {
  vec2 box = vec2(0.);
  // fit = none
  box.x = boxRatio * min(givenBoxSize.x / boxRatio, givenBoxSize.y);
  float noFitBoxWidth = box.x;
  if (u_fit == 1.) { // fit = contain
    box.x = boxRatio * min(u_resolution.x / boxRatio, u_resolution.y);
  } else if (u_fit == 2.) { // fit = cover
    box.x = boxRatio * max(u_resolution.x / boxRatio, u_resolution.y);
  }
  box.y = box.x / boxRatio;
  return vec3(box, noFitBoxWidth);
}

void main() {
  gl_Position = a_position;

  vec2 uv = gl_Position.xy * .5;
  vec2 boxOrigin = vec2(.5 - u_originX, u_originY - .5);
  vec2 givenBoxSize = vec2(u_worldWidth, u_worldHeight);
  givenBoxSize = max(givenBoxSize, vec2(1.)) * u_pixelRatio;
  float r = u_rotation * 3.14159265358979323846 / 180.;
  mat2 graphicRotation = mat2(cos(r), sin(r), -sin(r), cos(r));
  vec2 graphicOffset = vec2(-u_offsetX, u_offsetY);


  // ===================================================

  float fixedRatio = 1.;
  vec2 fixedRatioBoxGivenSize = vec2(
  (u_worldWidth == 0.) ? u_resolution.x : givenBoxSize.x,
  (u_worldHeight == 0.) ? u_resolution.y : givenBoxSize.y
  );

  v_objectBoxSize = getBoxSize(fixedRatio, fixedRatioBoxGivenSize).xy;
  vec2 objectWorldScale = u_resolution.xy / v_objectBoxSize;

  v_objectUV = uv;
  v_objectUV *= objectWorldScale;
  v_objectUV += boxOrigin * (objectWorldScale - 1.);
  v_objectUV += graphicOffset;
  v_objectUV /= u_scale;
  v_objectUV = graphicRotation * v_objectUV;

  // ===================================================

  v_responsiveBoxGivenSize = vec2(
  (u_worldWidth == 0.) ? u_resolution.x : givenBoxSize.x,
  (u_worldHeight == 0.) ? u_resolution.y : givenBoxSize.y
  );
  float responsiveRatio = v_responsiveBoxGivenSize.x / v_responsiveBoxGivenSize.y;
  vec2 responsiveBoxSize = getBoxSize(responsiveRatio, v_responsiveBoxGivenSize).xy;
  vec2 responsiveBoxScale = u_resolution.xy / responsiveBoxSize;

  #ifdef ADD_HELPERS
  v_responsiveHelperBox = uv;
  v_responsiveHelperBox *= responsiveBoxScale;
  v_responsiveHelperBox += boxOrigin * (responsiveBoxScale - 1.);
  #endif

  v_responsiveUV = uv;
  v_responsiveUV *= responsiveBoxScale;
  v_responsiveUV += boxOrigin * (responsiveBoxScale - 1.);
  v_responsiveUV += graphicOffset;
  v_responsiveUV /= u_scale;
  v_responsiveUV.x *= responsiveRatio;
  v_responsiveUV = graphicRotation * v_responsiveUV;
  v_responsiveUV.x /= responsiveRatio;

  // ===================================================

  float patternBoxRatio = givenBoxSize.x / givenBoxSize.y;
  vec2 patternBoxGivenSize = vec2(
  (u_worldWidth == 0.) ? u_resolution.x : givenBoxSize.x,
  (u_worldHeight == 0.) ? u_resolution.y : givenBoxSize.y
  );
  patternBoxRatio = patternBoxGivenSize.x / patternBoxGivenSize.y;

  vec3 boxSizeData = getBoxSize(patternBoxRatio, patternBoxGivenSize);
  v_patternBoxSize = boxSizeData.xy;
  float patternBoxNoFitBoxWidth = boxSizeData.z;
  vec2 patternBoxScale = u_resolution.xy / v_patternBoxSize;

  v_patternUV = uv;
  v_patternUV += graphicOffset / patternBoxScale;
  v_patternUV += boxOrigin;
  v_patternUV -= boxOrigin / patternBoxScale;
  v_patternUV *= u_resolution.xy;
  v_patternUV /= u_pixelRatio;
  if (u_fit > 0.) {
    v_patternUV *= (patternBoxNoFitBoxWidth / v_patternBoxSize.x);
  }
  v_patternUV /= u_scale;
  v_patternUV = graphicRotation * v_patternUV;
  v_patternUV += boxOrigin / patternBoxScale;
  v_patternUV -= boxOrigin;
  // x100 is a default multiplier between vertex and fragmant shaders
  // we use it to avoid UV presision issues
  v_patternUV *= .01;

  // ===================================================

  vec2 imageBoxSize;
  if (u_fit == 1.) { // contain
    imageBoxSize.x = min(u_resolution.x / u_imageAspectRatio, u_resolution.y) * u_imageAspectRatio;
  } else if (u_fit == 2.) { // cover
    imageBoxSize.x = max(u_resolution.x / u_imageAspectRatio, u_resolution.y) * u_imageAspectRatio;
  } else {
    imageBoxSize.x = min(10.0, 10.0 / u_imageAspectRatio * u_imageAspectRatio);
  }
  imageBoxSize.y = imageBoxSize.x / u_imageAspectRatio;
  vec2 imageBoxScale = u_resolution.xy / imageBoxSize;

  v_imageUV = uv;
  v_imageUV *= imageBoxScale;
  v_imageUV += boxOrigin * (imageBoxScale - 1.);
  v_imageUV += graphicOffset;
  v_imageUV /= u_scale;
  v_imageUV.x *= u_imageAspectRatio;
  v_imageUV = graphicRotation * v_imageUV;
  v_imageUV.x /= u_imageAspectRatio;

  v_imageUV += .5;
  v_imageUV.y = 1. - v_imageUV.y;
}`,s=8294400,c=class{parentElement;canvasElement;gl;program=null;uniformLocations={};fragmentShader;rafId=null;lastRenderTime=0;currentFrame=0;speed=0;currentSpeed=0;providedUniforms;mipmaps=[];hasBeenDisposed=!1;resolutionChanged=!0;textures=new Map;minPixelRatio;maxPixelCount;isSafari=f();uniformCache={};textureUnitMap=new Map;ownerDocument;constructor(e,t,n,r,i=0,a=0,o=2,c=s,l=[]){if(e?.nodeType===1)this.parentElement=e;else throw Error(`Paper Shaders: parent element must be an HTMLElement`);if(this.ownerDocument=e.ownerDocument,!this.ownerDocument.querySelector(`style[data-paper-shader]`)){let e=this.ownerDocument.createElement(`style`);e.innerHTML=d,e.setAttribute(`data-paper-shader`,``),this.ownerDocument.head.prepend(e)}let u=this.ownerDocument.createElement(`canvas`);this.canvasElement=u,this.parentElement.prepend(u),this.fragmentShader=t,this.providedUniforms=n,this.mipmaps=l,this.currentFrame=a,this.minPixelRatio=o,this.maxPixelCount=c;let f=u.getContext(`webgl2`,{antialias:!1,depth:!1,stencil:!1,...r});if(!f)throw Error(`Paper Shaders: WebGL is not supported in this browser`);this.gl=f,this.gl.pixelStorei(this.gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,!0),this.initProgram(),this.setupPositionAttribute(),this.setupUniforms(),this.setUniformValues(this.providedUniforms),this.setupResizeObserver(),visualViewport?.addEventListener(`resize`,this.handleVisualViewportChange),this.setupIntersectionObserver(),this.setSpeed(i),this.parentElement.setAttribute(`data-paper-shader`,``),this.parentElement.paperShaderMount=this,this.ownerDocument.addEventListener(`visibilitychange`,this.handleDocumentVisibilityChange)}initProgram=()=>{let e=u(this.gl,o,this.fragmentShader);e&&(this.program=e,this.gl.useProgram(e))};setupPositionAttribute=()=>{let e=this.gl.getAttribLocation(this.program,`a_position`),t=this.gl.createBuffer();this.gl.bindBuffer(this.gl.ARRAY_BUFFER,t),this.gl.bufferData(this.gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,-1,1,1,-1,1,1]),this.gl.STATIC_DRAW),this.gl.enableVertexAttribArray(e),this.gl.vertexAttribPointer(e,2,this.gl.FLOAT,!1,0,0)};setupUniforms=()=>{let e={u_time:this.gl.getUniformLocation(this.program,`u_time`),u_pixelRatio:this.gl.getUniformLocation(this.program,`u_pixelRatio`),u_resolution:this.gl.getUniformLocation(this.program,`u_resolution`)};Object.entries(this.providedUniforms).forEach(([t,n])=>{if(e[t]=this.gl.getUniformLocation(this.program,t),n instanceof HTMLImageElement){let n=`${t}AspectRatio`;e[n]=this.gl.getUniformLocation(this.program,n)}}),this.uniformLocations=e};renderScale=1;parentWidth=0;parentHeight=0;parentDevicePixelWidth=0;parentDevicePixelHeight=0;devicePixelsSupported=!1;intersectionObserver=null;isInViewport=!0;resizeObserver=null;setupResizeObserver=()=>{this.resizeObserver=new ResizeObserver(([e])=>{if(e?.borderBoxSize[0]){let t=e.devicePixelContentBoxSize?.[0];t!==void 0&&(this.devicePixelsSupported=!0,this.parentDevicePixelWidth=t.inlineSize,this.parentDevicePixelHeight=t.blockSize),this.parentWidth=e.borderBoxSize[0].inlineSize,this.parentHeight=e.borderBoxSize[0].blockSize}this.handleResize()}),this.resizeObserver.observe(this.canvasElement)};setupIntersectionObserver=()=>{let e=this.ownerDocument.defaultView;e?.IntersectionObserver&&(this.intersectionObserver=new e.IntersectionObserver(([e])=>{this.isInViewport=e?.isIntersecting??!0,this.updateCurrentSpeed()}),this.intersectionObserver.observe(this.parentElement))};handleVisualViewportChange=()=>{this.resizeObserver?.disconnect(),this.setupResizeObserver()};handleResize=()=>{let e=0,t=0,n=Math.max(1,window.devicePixelRatio),r=visualViewport?.scale??1;if(this.devicePixelsSupported){let i=Math.max(1,this.minPixelRatio/n);e=this.parentDevicePixelWidth*i*r,t=this.parentDevicePixelHeight*i*r}else{let i=Math.max(n,this.minPixelRatio)*r;if(this.isSafari){let e=p(this.ownerDocument);i*=Math.max(1,e)}e=Math.round(this.parentWidth)*i,t=Math.round(this.parentHeight)*i}let i=Math.sqrt(this.maxPixelCount)/Math.sqrt(e*t),a=Math.min(1,i),o=Math.round(e*a),s=Math.round(t*a),c=o/Math.round(this.parentWidth);(this.canvasElement.width!==o||this.canvasElement.height!==s||this.renderScale!==c)&&(this.renderScale=c,this.canvasElement.width=o,this.canvasElement.height=s,this.resolutionChanged=!0,this.gl.viewport(0,0,this.gl.canvas.width,this.gl.canvas.height),this.render(performance.now()))};render=e=>{if(this.hasBeenDisposed)return;if(this.program===null){console.warn(`Tried to render before program or gl was initialized`);return}let t=e-this.lastRenderTime;this.lastRenderTime=e,this.currentSpeed!==0&&(this.currentFrame+=t*this.currentSpeed),this.gl.clear(this.gl.COLOR_BUFFER_BIT),this.gl.uniform1f(this.uniformLocations.u_time,this.currentFrame*.001),this.resolutionChanged&&=(this.gl.uniform2f(this.uniformLocations.u_resolution,this.gl.canvas.width,this.gl.canvas.height),this.gl.uniform1f(this.uniformLocations.u_pixelRatio,this.renderScale),!1),this.gl.drawArrays(this.gl.TRIANGLES,0,6),this.currentSpeed===0?this.rafId=null:this.requestRender()};requestRender=()=>{this.rafId!==null&&cancelAnimationFrame(this.rafId),this.rafId=requestAnimationFrame(this.render)};setTextureUniform=(e,t)=>{if(!t.complete||t.naturalWidth===0)throw Error(`Paper Shaders: image for uniform ${e} must be fully loaded`);let{texture:n,textureUnit:r}=this.createTexture(e);this.gl.texImage2D(this.gl.TEXTURE_2D,0,this.gl.RGBA,this.gl.RGBA,this.gl.UNSIGNED_BYTE,t),this.mipmaps.includes(e)&&(this.gl.generateMipmap(this.gl.TEXTURE_2D),this.gl.texParameteri(this.gl.TEXTURE_2D,this.gl.TEXTURE_MIN_FILTER,this.gl.LINEAR_MIPMAP_LINEAR));let i=this.gl.getError();if(i!==this.gl.NO_ERROR||n===null){console.error(`Paper Shaders: WebGL error when uploading texture:`,i);return}this.textures.set(e,n);let a=this.uniformLocations[e];if(a){this.gl.uniform1i(a,r);let n=`${e}AspectRatio`,i=this.uniformLocations[n];if(i){let e=t.naturalWidth/t.naturalHeight;this.gl.uniform1f(i,e)}}};createTexture=e=>{let t=this.textures.get(e);t&&this.gl.deleteTexture(t),this.textureUnitMap.has(e)||this.textureUnitMap.set(e,this.textureUnitMap.size);let n=this.textureUnitMap.get(e);this.gl.activeTexture(this.gl.TEXTURE0+n);let r=this.gl.createTexture();return this.gl.bindTexture(this.gl.TEXTURE_2D,r),this.gl.texParameteri(this.gl.TEXTURE_2D,this.gl.TEXTURE_WRAP_S,this.gl.CLAMP_TO_EDGE),this.gl.texParameteri(this.gl.TEXTURE_2D,this.gl.TEXTURE_WRAP_T,this.gl.CLAMP_TO_EDGE),this.gl.texParameteri(this.gl.TEXTURE_2D,this.gl.TEXTURE_MIN_FILTER,this.gl.LINEAR),this.gl.texParameteri(this.gl.TEXTURE_2D,this.gl.TEXTURE_MAG_FILTER,this.gl.LINEAR),{texture:r,textureUnit:n}};areUniformValuesEqual=(e,t)=>e===t?!0:Array.isArray(e)&&Array.isArray(t)&&e.length===t.length?e.every((e,n)=>this.areUniformValuesEqual(e,t[n])):!1;setUniformValues=e=>{Object.entries(e).forEach(([e,t])=>{let n=t;if(t instanceof HTMLImageElement&&(n=`${t.src.slice(0,200)}|${t.naturalWidth}x${t.naturalHeight}`),this.areUniformValuesEqual(this.uniformCache[e],n))return;this.uniformCache[e]=n;let r=this.uniformLocations[e];if(!r)console.warn(`Uniform location for ${e} not found`);else if(t instanceof HTMLImageElement)this.setTextureUniform(e,t);else if(Array.isArray(t)){let n=null,i=null;if(t[0]!==void 0&&Array.isArray(t[0])){let r=t[0].length;if(t.every(e=>e.length===r))n=t.flat(),i=r;else{console.warn(`All child arrays must be the same length for ${e}`);return}}else n=t,i=n.length;switch(i){case 2:this.gl.uniform2fv(r,n);break;case 3:this.gl.uniform3fv(r,n);break;case 4:this.gl.uniform4fv(r,n);break;case 9:this.gl.uniformMatrix3fv(r,!1,n);break;case 16:this.gl.uniformMatrix4fv(r,!1,n);break;default:console.warn(`Unsupported uniform array length: ${i}`)}}else typeof t==`number`?this.gl.uniform1f(r,t):typeof t==`boolean`?this.gl.uniform1i(r,+!!t):console.warn(`Unsupported uniform type for ${e}: ${typeof t}`)})};getCurrentFrame=()=>this.currentFrame;setFrame=e=>{this.currentFrame=e,this.lastRenderTime=performance.now(),this.renderUnlessAnimating()};setSpeed=(e=1)=>{this.speed=e,this.updateCurrentSpeed()};updateCurrentSpeed=()=>{this.setCurrentSpeed(this.ownerDocument.hidden||!this.isInViewport?0:this.speed)};setCurrentSpeed=e=>{this.currentSpeed=e,this.rafId===null&&e!==0&&(this.lastRenderTime=performance.now(),this.rafId=requestAnimationFrame(this.render)),this.rafId!==null&&e===0&&(cancelAnimationFrame(this.rafId),this.rafId=null)};setMaxPixelCount=(e=s)=>{this.maxPixelCount=e,this.handleResize()};setMinPixelRatio=(e=2)=>{this.minPixelRatio=e,this.handleResize()};setUniforms=e=>{this.setUniformValues(e),this.providedUniforms={...this.providedUniforms,...e},this.renderUnlessAnimating()};renderUnlessAnimating=()=>{this.rafId===null&&this.render(performance.now())};handleDocumentVisibilityChange=()=>{this.updateCurrentSpeed()};dispose=()=>{this.hasBeenDisposed=!0,this.rafId!==null&&(cancelAnimationFrame(this.rafId),this.rafId=null),this.gl&&this.program&&(this.textures.forEach(e=>{this.gl.deleteTexture(e)}),this.textures.clear(),this.gl.deleteProgram(this.program),this.program=null,this.gl.bindBuffer(this.gl.ARRAY_BUFFER,null),this.gl.bindBuffer(this.gl.ELEMENT_ARRAY_BUFFER,null),this.gl.bindRenderbuffer(this.gl.RENDERBUFFER,null),this.gl.bindFramebuffer(this.gl.FRAMEBUFFER,null),this.gl.getError()),this.gl.getExtension(`WEBGL_lose_context`)?.loseContext(),this.resizeObserver&&=(this.resizeObserver.disconnect(),null),this.intersectionObserver&&=(this.intersectionObserver.disconnect(),null),visualViewport?.removeEventListener(`resize`,this.handleVisualViewportChange),this.ownerDocument.removeEventListener(`visibilitychange`,this.handleDocumentVisibilityChange),this.uniformLocations={},this.canvasElement.remove(),delete this.parentElement.paperShaderMount}};function l(e,t,n){let r=e.createShader(t);return r?(e.shaderSource(r,n),e.compileShader(r),e.getShaderParameter(r,e.COMPILE_STATUS)?r:(console.error(`An error occurred compiling the shaders: `+e.getShaderInfoLog(r)),e.deleteShader(r),null)):null}function u(e,t,n){let r=e.getShaderPrecisionFormat(e.FRAGMENT_SHADER,e.MEDIUM_FLOAT),i=r?r.precision:null;i&&i<23&&(t=t.replace(/precision\s+(lowp|mediump)\s+float;/g,`precision highp float;`),n=n.replace(/precision\s+(lowp|mediump)\s+float/g,`precision highp float`).replace(/\b(uniform|varying|attribute)\s+(lowp|mediump)\s+(\w+)/g,`$1 highp $3`));let a=l(e,e.VERTEX_SHADER,t),o=l(e,e.FRAGMENT_SHADER,n);if(!a||!o)return null;let s=e.createProgram();return s?(e.attachShader(s,a),e.attachShader(s,o),e.linkProgram(s),e.getProgramParameter(s,e.LINK_STATUS)?(e.detachShader(s,a),e.detachShader(s,o),e.deleteShader(a),e.deleteShader(o),s):(console.error(`Unable to initialize the shader program: `+e.getProgramInfoLog(s)),e.deleteProgram(s),e.deleteShader(a),e.deleteShader(o),null)):null}var d=`@layer paper-shaders {
  :where([data-paper-shader]) {
    isolation: isolate;
    position: relative;

    & > canvas {
      contain: strict;
      display: block;
      position: absolute;
      inset: 0;
      z-index: -1;
      width: 100%;
      height: 100%;
      border-radius: inherit;
      corner-shape: inherit;
    }
  }
}`;function f(){let e=navigator.userAgent.toLowerCase();return e.includes(`safari`)&&!e.includes(`chrome`)&&!e.includes(`android`)}function p(e){let t=visualViewport?.scale??1,n=visualViewport?.width??window.innerWidth,r=window.innerWidth-e.documentElement.clientWidth,i=t*n+r,a=outerWidth/i,o=Math.round(100*a);return o%5==0?o/100:o===33?1/3:o===67?2/3:o===133?4/3:a}var m=`
#define TWO_PI 6.28318530718
#define PI 3.14159265358979323846
`,h=`
vec2 rotate(vec2 uv, float th) {
  return mat2(cos(th), sin(th), -sin(th), cos(th)) * uv;
}
`,g=`
  float hash21(vec2 p) {
    p = fract(p * vec2(0.3183099, 0.3678794)) + 0.1;
    p += dot(p, p + 19.19);
    return fract(p.x * p.y);
  }
`,_={maxColorCount:10},v=`#version 300 es
precision mediump float;

uniform float u_time;

uniform vec4 u_colors[${_.maxColorCount}];
uniform float u_colorsCount;

uniform float u_distortion;
uniform float u_swirl;
uniform float u_grainMixer;
uniform float u_grainOverlay;

in vec2 v_objectUV;
out vec4 fragColor;

${m}
${h}
${g}

float valueNoise(vec2 st) {
  vec2 i = floor(st);
  vec2 f = fract(st);
  float a = hash21(i);
  float b = hash21(i + vec2(1.0, 0.0));
  float c = hash21(i + vec2(0.0, 1.0));
  float d = hash21(i + vec2(1.0, 1.0));
  vec2 u = f * f * (3.0 - 2.0 * f);
  float x1 = mix(a, b, u.x);
  float x2 = mix(c, d, u.x);
  return mix(x1, x2, u.y);
}

float noise(vec2 n, vec2 seedOffset) {
  return valueNoise(n + seedOffset);
}

vec2 getPosition(int i, float t) {
  float a = float(i) * .37;
  float b = .6 + fract(float(i) / 3.) * .9;
  float c = .8 + fract(float(i + 1) / 4.);

  float x = sin(t * b + a);
  float y = cos(t * c + a * 1.5);

  return .5 + .5 * vec2(x, y);
}

void main() {
  vec2 uv = v_objectUV;
  uv += .5;
  vec2 grainUV = uv * 1000.;

  float mixerGrain = 0.;
  if (u_grainMixer > 0.) {
    mixerGrain = .4 * u_grainMixer * (noise(grainUV, vec2(0.)) - .5);
  }

  const float firstFrameOffset = 41.5;
  float t = .5 * (u_time + firstFrameOffset);

  float radius = smoothstep(0., 1., length(uv - .5));
  float center = 1. - radius;
  for (float i = 1.; i <= 2.; i++) {
    uv.x += u_distortion * center / i * sin(t + i * .4 * smoothstep(.0, 1., uv.y)) * cos(.2 * t + i * 2.4 * smoothstep(.0, 1., uv.y));
    uv.y += u_distortion * center / i * cos(t + i * 2. * smoothstep(.0, 1., uv.x));
  }

  vec2 uvRotated = uv;
  uvRotated -= vec2(.5);
  float angle = 3. * u_swirl * radius;
  uvRotated = rotate(uvRotated, -angle);
  uvRotated += vec2(.5);

  vec3 color = vec3(0.);
  float opacity = 0.;
  float totalWeight = 0.;

  for (int i = 0; i < ${_.maxColorCount}; i++) {
    if (i >= int(u_colorsCount)) break;

    vec2 pos = getPosition(i, t) + mixerGrain;
    vec3 colorFraction = u_colors[i].rgb * u_colors[i].a;
    float opacityFraction = u_colors[i].a;

    float dist = length(uvRotated - pos);

    dist = pow(dist, 3.5);
    float weight = 1. / (dist + 1e-3);
    color += colorFraction * weight;
    opacity += opacityFraction * weight;
    totalWeight += weight;
  }

  color /= max(1e-4, totalWeight);
  opacity /= max(1e-4, totalWeight);

  if (u_grainOverlay > 0.) {
    float grainOverlay = valueNoise(rotate(grainUV, 1.) + vec2(3.));
    grainOverlay = mix(grainOverlay, valueNoise(rotate(grainUV, 2.) + vec2(-1.)), .5);
    grainOverlay = pow(grainOverlay, 1.3);

    float grainOverlayV = grainOverlay * 2. - 1.;
    vec3 grainOverlayColor = vec3(step(0., grainOverlayV));
    float grainOverlayStrength = (u_grainOverlay <= 1. ? u_grainOverlay : sqrt(u_grainOverlay)) * abs(grainOverlayV);
    grainOverlayStrength = pow(grainOverlayStrength, .8);
    color = mix(color, grainOverlayColor, min(1., .35 * grainOverlayStrength));

    opacity += .5 * grainOverlayStrength;
  }
  opacity = clamp(opacity, 0., 1.);

  fragColor = vec4(color, opacity);
}
`;function y(e){if(Array.isArray(e))return e.length===4?e:e.length===3?[...e,1]:T;if(typeof e!=`string`)return T;let t,n,r,i=1;if(e.startsWith(`#`))[t,n,r,i]=b(e);else if(e.startsWith(`rgb`)){let a=x(e);if(a===null)return T;[t,n,r,i]=a}else if(e.startsWith(`hsl`)){let a=S(e);if(a===null)return T;[t,n,r,i]=C(a)}else return console.error(`Unsupported color format`,e),T;return[w(t,0,1),w(n,0,1),w(r,0,1),w(i,0,1)]}function b(e){return e=e.replace(/^#/,``),(e.length===3||e.length===4)&&(e=e.split(``).map(e=>e+e).join(``)),e.length===6&&(e+=`ff`),/^[0-9a-f]{8}$/i.test(e)?[parseInt(e.slice(0,2),16)/255,parseInt(e.slice(2,4),16)/255,parseInt(e.slice(4,6),16)/255,parseInt(e.slice(6,8),16)/255]:(console.warn(`Invalid hex color`),T)}function x(e){let t=e.match(/^rgba?\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([0-9.]+))?\s*\)$/i);return t?[parseInt(t[1]??`0`)/255,parseInt(t[2]??`0`)/255,parseInt(t[3]??`0`)/255,t[4]===void 0?1:parseFloat(t[4])]:null}function S(e){let t=e.match(/^hsla?\s*\(\s*(\d+)\s*,\s*(\d+)%\s*,\s*(\d+)%\s*(?:,\s*([0-9.]+))?\s*\)$/i);return t?[parseInt(t[1]??`0`),parseInt(t[2]??`0`),parseInt(t[3]??`0`),t[4]===void 0?1:parseFloat(t[4])]:null}function C(e){let[t,n,r,i]=e,a=t/360,o=n/100,s=r/100,c,l,u;if(n===0)c=l=u=s;else{let e=(e,t,n)=>(n<0&&(n+=1),n>1&&--n,n<1/6?e+(t-e)*6*n:n<1/2?t:n<2/3?e+(t-e)*(2/3-n)*6:e),t=s<.5?s*(1+o):s+o-s*o,n=2*s-t;c=e(n,t,a+1/3),l=e(n,t,a),u=e(n,t,a-1/3)}return[c,l,u,i]}var w=(e,t,n)=>Math.min(Math.max(e,t),n),T=[.5,.5,.5,1],E=e(t(),1),D=[`#626262`,`#414141`,`#858585`,`#b5b5b5`].map(y),O=[`#c4c4c4`,`#969696`,`#dcdcdc`,`#efefef`].map(y),k=Math.PI/180,A=Array.from({length:256},(e,t)=>{let n=t/255;return n<=.04045?n/12.92:((n+.055)/1.055)**2.4});function j(e){let t=Array.from({length:360},(e,t)=>({degrees:t,chroma:0,count:0})),n=0,r=0,i=0;for(let a=0;a<e.length;a+=4){if(e[a+3]<128)continue;let o=Math.max(e[a],e[a+1],e[a+2]),s=Math.min(e[a],e[a+1],e[a+2]);n++;let c=A[e[a]],l=A[e[a+1]],u=A[e[a+2]],d=Math.cbrt(.4122214708*c+.5363325363*l+.0514459929*u),f=Math.cbrt(.2119034982*c+.6806995451*l+.1073969566*u),p=Math.cbrt(.0883024619*c+.2817188376*l+.6299787005*u),m=1.9779984951*d-2.428592205*f+.4505937099*p,h=.0259040371*d+.7827717662*f-.808675766*p,g=Math.hypot(m,h);if(o-s<=16||g<.025){r++,i+=(o+s)/510;continue}let _=t[(Math.round(Math.atan2(h,m)/k)+360)%360];_.count++,_.chroma+=g}return{bins:t,opaque:n,neutral:r,brightness:i}}function M(e,t){let n=Math.abs(e-t);return Math.min(n,360-n)}function N(e,t,n){let r,i=0;for(let a=0;a<360;a+=5){let o=0,s=0;for(let t=a;t<a+45;t++){let n=e[t%360];o+=n.count,s+=n.chroma}if(o<t)continue;let c=o/2,l=a;for(;c>e[l%360].count;)c-=e[l%360].count,l++;l%=360,s/=o;let u=n?Math.sqrt(o)*s*Math.sin(M(n.degrees,l)*k/2)**2:o*Math.sqrt(s);u>i&&(i=u,r={degrees:l,chroma:s,count:o})}return r}function P(e,t){let n=e=>L(e,t?.66:.53,.23),r=()=>({mesh:t?D:O,control:n()});if(!e?.length)return r();let{bins:i,opaque:a,neutral:o,brightness:s}=j(e);if(!a)return r();let c=a*.015,l=N(i,c),u=!l||o>=a*.6,d=u?void 0:l,f=u?l:void 0;if(d){for(let e of i)M(d.degrees,e.degrees)<55&&(e.count=e.chroma=0);f=N(i,c,d)}let[p,m]=F(t,d,o?s/o:.5),h=n(f??d);return{mesh:[L(d,p+(m-p)*.48,.21),L(d,p,.21),L(d,m,.2),f?L(f,t?.66:.59,.23):L(d,p+(m-p)*.75,.19)],control:h}}function F(e,t,n){return t?e?[.46,.86]:[.66,.92]:e?[.18+.24*n,.55+.27*n]:[.5+.2*n,.84+.14*n]}function I(e){return e<=.0031308?12.92*e:1.055*e**(1/2.4)-.055}function L(e,t,n){let r=(e?.degrees??0)*k,i=Math.cos(r),a=Math.sin(r),o=Math.min(n,(e?.chroma??0)*2.3);for(;o>.001;){let e=o*i,n=o*a,r=(t+.3963377774*e+.2158037573*n)**3,s=(t-.1055613458*e-.0638541728*n)**3,c=(t-.0894841775*e-1.291485548*n)**3,l=4.0767416621*r-3.3077115913*s+.2309699292*c,u=-1.2684380046*r+2.6097574011*s-.3413193965*c,d=-.0041960863*r-.7034186147*s+1.707614701*c;if(Math.min(l,u,d)>=0&&Math.max(l,u,d)<=1)return[I(l),I(u),I(d),1];o*=.9}let s=I(t**3);return[s,s,s,1]}function R(e,t,n){return e.map(([e,r,i],a)=>[e+(t[a][0]-e)*n,r+(t[a][1]-r)*n,i+(t[a][2]-i)*n,1])}var z=.1,B=.1;function V(e,t){let n=Math.ceil(165*t/e),r=Math.ceil(2400*t/e),i=.05,a=0,o=0,s=0;return(e,t)=>{let c=0;for(let t=n;t<r;t++)c+=10**(e[t]/10);let l=Math.sqrt(c);i=Math.max(.012,i*Math.exp(-t*.22),l);let u=Math.max(0,(l-.012*.23)/i),d=u>a?.085:.29;a+=(u-a)*(1-Math.exp(-t/d)),o+=(Math.min(1,2.65*a)-o)*(1-Math.exp(-t/.36)),s+=t;let f=.92*Math.sin(s*.64)-.5*Math.sin(s*1.19);return z+B*(.2444*a**.69+.086*o*f)}}function H(e){e.track.stop()}function U(e,t){let n=e.captureStream?.bind(e);if(!n||!window.AudioContext)return;let r,i,a=0;function o(){cancelAnimationFrame(a),i&&(i.onaddtrack=H,i.getTracks().forEach(e=>e.stop())),i=void 0,r?.close().catch(()=>{}),r=void 0}let s=()=>{if(document.hidden||e.paused||e.readyState<2)return o();if(!i?.active){o();try{i=n(),r=new AudioContext;let e=r.createAnalyser();e.fftSize=2048,e.smoothingTimeConstant=.18,r.createMediaStreamSource(i).connect(e);let o=new Float32Array(e.frequencyBinCount),s=V(r.sampleRate,e.fftSize),c=performance.now();function l(n){n-c>=31&&(e.getFloatFrequencyData(o),t(s(o,Math.min(.09,(n-c)/1e3))),c=n),a=requestAnimationFrame(l)}a=requestAnimationFrame(l)}catch{o()}}};return s(),e.addEventListener(`playing`,s),document.addEventListener(`visibilitychange`,s),()=>{e.removeEventListener(`playing`,s),document.removeEventListener(`visibilitychange`,s),o()}}var W=n(),G={u_colors:D,u_colorsCount:D.length,u_swirl:.1,u_distortion:.8,u_grainMixer:0,u_grainOverlay:0,u_fit:1,u_originX:0,u_originY:0,u_scale:1,u_rotation:0,u_offsetX:0,u_offsetY:0,u_worldWidth:0,u_worldHeight:0};function K(e,t,n,r){let i=getComputedStyle(e).getPropertyValue(t).trim(),a=parseFloat(i)*(i.endsWith(`ms`)?1:1e3);if(n||!(a>0)){r(1);return}let o=performance.now(),s=requestAnimationFrame(c);function c(e){let t=Math.min(1,Math.max(0,(e-o)/a));r(t*t*(3-2*t)),t<1&&(s=requestAnimationFrame(c))}return()=>cancelAnimationFrame(s)}function q(e){let t=e.parentElement,n=t.querySelector(`#playing`),r=t.querySelector(`[data-slot="scroll-area-viewport"]`);if(!n||!r)return;let i=()=>{let t=e.getBoundingClientRect(),r=n.getBoundingClientRect().top-t.top;e.style.setProperty(`--fade-top`,`${Math.max(0,r-Math.min(36,t.width*.09))}px`)},a=new ResizeObserver(i);return a.observe(e),a.observe(n),a.observe(n.parentElement),r.addEventListener(`scroll`,i),i(),()=>{a.disconnect(),r.removeEventListener(`scroll`,i)}}function J([e,t,n]){return`rgb(${e*255} ${t*255} ${n*255})`}var Y=new WeakMap;function X({track:e,cover:t,playing:n,audio:o}){let s=(0,E.useRef)(null),l=(0,E.useRef)(null),u=(0,E.useRef)(D),d=(0,E.useRef)({speed:0,swirl:G.u_swirl}),f=a(`(prefers-reduced-motion: reduce)`),p=i().resolvedTheme!==`light`,m=r(e),h=m?t?.src===m?t.pixels:void 0:null;return(0,E.useLayoutEffect)(()=>q(s.current),[e.track_id]),(0,E.useEffect)(()=>{let e=s.current,t=o.current,n=t&&Y.get(t);u.current=n?.colours??D;try{l.current=new c(e,v,{...G,u_colors:u.current},{},0,n?.frame??0,1,921600)}catch{e.replaceChildren();return}let r=l.current,i=()=>{l.current===r&&(t&&Y.set(t,{frame:r.getCurrentFrame(),colours:u.current}),r.canvasElement.removeEventListener(`webglcontextlost`,i),r.dispose(),l.current=null)};return r.canvasElement.addEventListener(`webglcontextlost`,i),i},[o]),(0,E.useEffect)(()=>{if(!l.current)return;let e=n&&!f,t=+!!e,r=d.current,{speed:i,swirl:a}=r,c=G.u_swirl,u=0,p=()=>{r.swirl=a+(c-a)*u,l.current?.setUniforms({u_swirl:r.swirl})},m=e&&o.current?U(o.current,e=>{c=e,p()}):void 0,h=K(s.current,`--motion-progress`,f,e=>{u=e,r.speed=i+(t-i)*e,l.current?.setSpeed(r.speed),p()});return()=>{m?.(),h?.()}},[o,n,f,e.track_id]),(0,E.useEffect)(()=>{let e=s.current;if(h===void 0)return;let{mesh:t,control:n}=P(h,p),[r,i]=t,a=e.parentElement;a.style.setProperty(`--sleeve-primary`,J(p?r:i)),a.style.setProperty(`--sleeve-accent`,J(n));let o=u.current;if(o!==t)return K(e,`--motion-palette`,f,n=>{if(u.current=n===1?t:R(o,t,n),l.current)l.current.setUniforms({u_colors:u.current});else{let[t,n,r,i]=u.current,a=[i,t,n,r].map(J);e.style.backgroundImage=`linear-gradient(152deg,${a.join(`,`)})`}})},[h,p,f]),(0,W.jsx)(`div`,{ref:s,"aria-hidden":`true`,className:`player-backdrop`})}export{X as default};