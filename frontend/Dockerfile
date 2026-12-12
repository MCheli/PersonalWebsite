FROM node:24.24.0-alpine3.24@sha256:0a86784c21bbebb1d901d01fcfb06659da580c0d7e81a712d93e4fa2fb3a89f0 AS builder

WORKDIR /app

# pnpm lives in this build stage only (the runner below strips npm and corepack and has no pnpm).
# Same version as "packageManager" in package.json.
RUN npm install -g --no-audit --no-fund pnpm@10.34.9

# Build context is the repo root so content/ can be shared with the API.
# .npmrc carries the pnpm settings (hoisted node_modules, npm's legacy peer handling).
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/.npmrc ./

# --ignore-scripts skips the `nuxt prepare` postinstall which needs source files
# that haven't been copied yet. `pnpm run build` runs prepare itself.
# --frozen-lockfile installs exactly pnpm-lock.yaml, so a rebuild never pulls new library versions.
RUN pnpm install --frozen-lockfile --ignore-scripts

COPY frontend/ ./
# Replace the dev symlink with the real content directory (services, resume, projects)
RUN rm -f ./content
COPY content/ ./content/

RUN pnpm run build

# Production image
FROM node:24.24.0-alpine3.24@sha256:0a86784c21bbebb1d901d01fcfb06659da580c0d7e81a712d93e4fa2fb3a89f0 AS runner

WORKDIR /app

# Take Alpine security fixes newer than the base tag and create a non-root user.
# The runtime only needs `node`: strip npm, npx, corepack and yarn (and their bundled deps).
# No curl: the healthcheck uses busybox wget.
# zlib is named with a floor so the build fails rather than ship a zlib older than 1.4-r0.
RUN apk upgrade --no-cache && \
    apk add --no-cache --upgrade 'zlib>=1.4-r0' && \
    rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
           /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
           /usr/local/bin/yarn /usr/local/bin/yarnpkg /opt/yarn-* /root/.npm && \
    addgroup -g 1001 -S nodejs && \
    adduser -S nuxtjs -u 1001

# Copy built application
COPY --from=builder --chown=nuxtjs:nodejs /app/.output /app/.output

# Nitro serves .output/public itself: its asset manifest resolves "../public/<file>" from
# .output/server (globalThis._importMeta_.url is set in .output/server/index.mjs), so no
# symlinks into server/chunks/public are needed. Verified on Nuxt 3.21 by running
# `node .output/server/index.mjs` from a foreign cwd and fetching /favicon.png and /_nuxt/*.

USER nuxtjs

EXPOSE 3000

ENV PORT=3000
ENV HOST=0.0.0.0
ENV NODE_ENV=production

HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD wget -q --spider http://127.0.0.1:3000/ || exit 1

CMD ["node", ".output/server/index.mjs"]