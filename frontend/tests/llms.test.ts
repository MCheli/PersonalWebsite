import { describe, expect, it } from 'vitest'
import { content, publicServices, serviceHref } from '~/utils/content'
import { llmsFullTxt, llmsTxt } from '~/utils/llms'
import { cloneContent } from './helpers'

describe('/llms.txt', () => {
  const txt = llmsTxt(content)
  const { basics } = content.resume

  it('follows llmstxt.org: H1 name, blockquote summary, then H2 sections of links', () => {
    const lines = txt.split('\n')
    expect(lines[0]).toBe(`# ${basics.name}`)
    expect(lines[2]).toBe(`> ${basics.description}`)
    expect(txt.match(/^# /gm)).toHaveLength(1)
    expect(txt).toMatch(/^## Site$/m)
    expect(txt).toMatch(/^## Projects$/m)
    expect(txt).toMatch(/^## Optional$/m)
  })

  it('links the pages, the PDF and the full text', () => {
    for (const path of ['/', '/resume', '/projects', '/privacy', '/Mark-Cheli-Resume.pdf', '/llms-full.txt']) {
      expect(txt).toContain(`(https://www.markcheli.com${path})`)
    }
  })

  it('links every project that has somewhere to go, the public sites included', () => {
    for (const project of content.projects.projects) {
      const href = project.url ?? project.demo ?? project.repo
      if (href !== undefined) expect(txt).toContain(`- [${project.name}](${href}): ${project.tagline}`)
    }
    expect(txt).toContain('(https://server.markcheli.com)')
    expect(txt).toContain('(https://rigready.io)')
  })

  it('carries the contact links from resume.json and nothing job-seeking', () => {
    expect(txt).toContain(`mailto:${basics.email}`)
    for (const profile of basics.profiles) expect(txt).toContain(`(${profile.url})`)
    expect(txt).not.toMatch(/open to|available for|hire me/i)
  })

  it('follows content: a changed fact shows up', () => {
    const c = cloneContent()
    c.resume.basics.description = 'A different line.'
    expect(llmsTxt(c)).toContain('> A different line.')
  })
})

describe('/llms-full.txt', () => {
  const full = llmsFullTxt(content)

  it('carries the summary, every job, project and service', () => {
    expect(full).toContain(content.resume.basics.summary)
    for (const job of content.resume.work) expect(full).toContain(job.position)
    for (const project of content.projects.projects) expect(full).toContain(`### ${project.name}`)
    for (const item of content.now.items) expect(full).toContain(item)
    for (const category of content.catalog.categories) {
      for (const service of category.services) expect(full).toContain(service.name)
    }
  })

  it('links public services and leaves LAN-only ones as names', () => {
    for (const service of publicServices(content.catalog)) {
      expect(full).toContain(`[${service.name}](${serviceHref(service)})`)
    }
    const lan = content.catalog.categories.flatMap(c => c.services.filter(s => c.lanOnly === true || s.lanOnly === true))
    for (const service of lan) expect(full).not.toContain(`[${service.name}](`)
    expect(full).not.toContain('.ops.markcheli.com')
  })
})
