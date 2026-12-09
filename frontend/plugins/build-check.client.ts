// Reload an open tab onto a new deploy; the rules are in utils/buildCheck.ts.
import { startBuildCheck } from '~/utils/buildCheck'

export default defineNuxtPlugin(() => {
  const { app } = useRuntimeConfig()
  startBuildCheck({
    buildId: app.buildId,
    latestUrl: `${app.baseURL.replace(/\/$/, '')}${app.buildAssetsDir.replace(/\/$/, '')}/builds/latest.json`
  })
})
