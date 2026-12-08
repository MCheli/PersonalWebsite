/**
 * /llms.txt and /llms-full.txt (llmstxt.org): the site as Markdown for language
 * models, built from content/ on every request by server/routes/, so they never
 * drift from the pages. llms.txt is the short index; llms-full.txt carries the
 * text the pages carry (the same facts SeoContent server-renders on /).
 */
import { RESUME_PDF_PATH } from '~/commands/open'
import type { Project, SiteContent } from '~/types/content'
import { dateRange, featuredFirst, locationLine, serviceHref, siteUrl } from '~/utils/content'

export const LLMS_PATH = '/llms.txt'
export const LLMS_FULL_PATH = '/llms-full.txt'

/** Where a project is best seen: the live site, else the demo, else the code. */
const projectHref = (project: Project): string | undefined => project.url ?? project.demo ?? project.repo

const projectLinks = (project: Project): string => [
  project.url === undefined ? undefined : `live: ${project.url}`,
  project.demo === undefined ? undefined : `demo: ${project.demo}`,
  project.repo === undefined ? undefined : `code: ${project.repo}`
].filter(Boolean).join(' · ')

const header = (c: SiteContent): string[] => {
  const { basics } = c.resume
  return [
    `# ${basics.name}`,
    '',
    `> ${basics.description}`,
    '',
    `${basics.label}. ${locationLine(c.resume)}.`
  ]
}

const contact = (c: SiteContent): string[] => {
  const { basics } = c.resume
  return [
    '## Contact',
    '',
    `- [Email](mailto:${basics.email}): ${basics.email}`,
    ...basics.profiles.map(p => `- [${p.network}](${p.url})`)
  ]
}

export const llmsTxt = (c: SiteContent): string => {
  const base = siteUrl(c.resume)
  const projects = featuredFirst(c.projects)
  const lines = [
    ...header(c),
    '',
    '## Site',
    '',
    `- [Home](${base}/): who I am, what I've built and how to reach me; a terminal you can type into, with the same text server-rendered`,
    `- [Resume](${base}/resume): work history, education and skills ([PDF](${base}${RESUME_PDF_PATH}))`,
    `- [Projects](${base}/projects): everything below, with what each one does and what it's built with`,
    `- [Privacy](${base}/privacy): how this site and my self-hosted apps handle data`,
    '',
    '## Projects',
    '',
    ...projects.flatMap((p) => {
      const href = projectHref(p)
      return href === undefined ? [] : [`- [${p.name}](${href}): ${p.tagline}`]
    }),
    '',
    ...contact(c),
    '',
    '## Optional',
    '',
    `- [Full text](${base}${LLMS_FULL_PATH}): the resume, every project, now and the homelab catalog in one file`,
    ...(c.catalog.host.repo === undefined ? [] : [`- [Homelab infrastructure as code](${c.catalog.host.repo})`])
  ]
  return `${lines.join('\n')}\n`
}

export const llmsFullTxt = (c: SiteContent): string => {
  const { resume, catalog, now } = c
  const base = siteUrl(resume)
  const lines = [
    ...header(c),
    '',
    resume.basics.summary,
    '',
    `Site: ${base}/ · Resume: ${base}/resume (PDF: ${base}${RESUME_PDF_PATH}) · Projects: ${base}/projects`,
    '',
    ...contact(c),
    '',
    '## Experience',
    '',
    ...resume.work.flatMap(job => [
      `### ${job.position}, ${job.name} (${dateRange(job.startDate, job.endDate)})`,
      '',
      job.summary,
      ...(job.highlights.length > 0 ? ['', ...job.highlights.map(h => `- ${h}`)] : []),
      ''
    ]),
    '## Education',
    '',
    ...resume.education.map(edu =>
      `- ${edu.studyType} ${edu.area}, ${edu.institution} (${dateRange(edu.startDate, edu.endDate)})${edu.score === undefined ? '' : `, ${edu.score}`}`
    ),
    '',
    '## Skills',
    '',
    ...resume.skills.map(group => `- ${group.name}: ${group.keywords.join(', ')}`),
    '',
    '## Projects',
    '',
    ...featuredFirst(c.projects).flatMap(p => [
      `### ${p.name}`,
      '',
      `${p.tagline} ${p.description}`,
      '',
      `Built with ${p.stack.join(', ')}.${projectLinks(p) === '' ? '' : ` ${projectLinks(p)}`}`,
      ...(p.highlights.length > 0 ? ['', ...p.highlights.map(h => `- ${h}`)] : []),
      ''
    ]),
    `## Now (updated ${now.updated})`,
    '',
    ...now.items.map(item => `- ${item}`),
    '',
    `## Homelab: ${catalog.host.displayName}`,
    '',
    `This site is served from a ${catalog.host.hardware} (${catalog.host.cpu}, ${catalog.host.memory}, ${catalog.host.os}). ${catalog.host.stack}.`,
    ...catalog.categories.flatMap(category => [
      '',
      `### ${category.title}`,
      '',
      ...category.services.map((s) => {
        const href = serviceHref(s)
        const name = href === undefined || s.lanOnly === true || category.lanOnly === true ? s.name : `[${s.name}](${href})`
        return `- ${name}${s.description === undefined ? '' : `: ${s.description}`}`
      })
    ])
  ]
  return `${lines.join('\n')}\n`
}
