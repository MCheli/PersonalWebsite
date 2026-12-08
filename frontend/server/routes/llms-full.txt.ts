// /llms-full.txt, built from content/ by utils/llms.ts.
import { content } from '~/utils/content'
import { llmsFullTxt } from '~/utils/llms'

export default defineEventHandler((event) => {
  setResponseHeader(event, 'Content-Type', 'text/plain; charset=utf-8')
  return llmsFullTxt(content)
})
