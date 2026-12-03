import restaurant from '../../assets/landing/restaurant.webp';
import school from '../../assets/landing/school.webp';
import clinic from '../../assets/landing/clinic.webp';
import commerce from '../../assets/landing/commerce.webp';

export const navigation = [
  ['Product', '#product'], ['Solutions', '#solutions'], ['Features', '#features'],
  ['Pricing', '#pricing'], ['Resources', '#faq'],
];

export const conversations = [
  {
    business: 'The Corner Table',
    label: 'Book a table',
    question: 'Can I book a table for two this Friday at 7?',
    answer: 'Of course! I found a table for two this Friday at 7:00 PM and booked it for you.',
    action: 'Reservation confirmed',
    detail: 'Friday · 7:00 PM · 2 guests',
    icon: 'calendar',
  },
  {
    business: 'The Corner Table',
    label: 'Ask about the menu',
    question: 'Do you have vegetarian options?',
    answer: 'Yes! The seasonal mushroom risotto and margherita pizza are both vegetarian.',
    action: 'Menu consulted',
    detail: 'Seasonal menu.pdf',
    icon: 'book',
  },
];

export const steps = [
  { icon: 'file', title: 'Add your business knowledge', description: 'Upload documents and add the information customers ask for, from hours and policies to service details.' },
  { icon: 'sliders', title: 'Create your AI agent', description: 'Set its role, tone, and available actions so it responds like an extension of your team.' },
  { icon: 'globe', title: 'Deploy anywhere', description: 'Embed your agent on your website so customers can get help right where they need it.' },
];

export const features = [
  { icon: 'book', title: 'Business Knowledge Integration', description: 'Give your agent access to the documents, FAQs, and business information it needs to answer accurately.' },
  { icon: 'sparkle', title: 'Intelligent AI Agents', description: 'Understand questions in natural language and respond in context.' },
  { icon: 'code', title: 'Website Chatbot Integration', description: 'Put a helpful, branded assistant directly on your website.' },
  { icon: 'clock', title: 'Automated Customer Support', description: 'Answer routine questions around the clock.' },
  { icon: 'bolt', title: 'Action-Based Agent Capabilities', description: 'Enable tasks such as reservations and appointments with the tools you configure.' },
  { icon: 'chat', title: 'Business-Specific Responses', description: 'Give customers answers grounded in the way your business works.' },
  { icon: 'layers', title: 'Centralized Agent Management', description: 'Manage agents, update knowledge, and configure deployments in one workspace.' },
];

export const industries = [
  { id: 'restaurants', icon: 'food', title: 'Restaurants', image: restaurant, description: 'Answer menu questions, share opening hours, and help diners reserve a table.' },
  { id: 'education', icon: 'school', title: 'Education', image: school, description: 'Guide prospective students and parents through admissions, programs, and school policies.' },
  { id: 'clinics', icon: 'clinic', title: 'Healthcare clinics', image: clinic, description: 'Share clinic hours and service information, and help visitors request appointments.' },
  { id: 'ecommerce', icon: 'bag', title: 'E-commerce', image: commerce, description: 'Answer product questions and explain shipping, exchanges, and return policies.' },
  { id: 'services', icon: 'briefcase', title: 'Service businesses', description: 'Explain your services, answer common questions, and help customers book the next step.' },
];

export const showcase = [
  { id: 'setup', icon: 'sliders', label: 'Agent setup', title: 'Give your agent a role', description: 'Define how your agent introduces itself, the tone it uses, and the tools it can access.' },
  { id: 'knowledge', icon: 'book', label: 'Knowledge base', title: 'Keep answers grounded', description: 'Add the real business materials your agent can consult as it answers customer questions.' },
  { id: 'website', icon: 'globe', label: 'Website chat', title: 'Meet customers on your site', description: 'Embed the chat on your website and tailor its presentation to your business.' },
  { id: 'actions', icon: 'bolt', label: 'Agent actions', title: 'Turn a conversation into a task', description: 'Once an action is configured, your agent can use it and report the result in the conversation.' },
];

export const plans = [
  { name: 'Free', description: 'For exploring the platform and building your first agent.' },
  { name: 'Pro', description: 'For teams looking to automate more customer conversations.' },
  { name: 'Business', description: 'For organizations planning broader agent deployments.' },
];

export const questions = [
  ['How do AI agents work?', 'An agent interprets customer questions, consults the business knowledge you provide, and responds in context. It can also use the actions you enable.'],
  ['How do I add my business information?', 'Upload relevant documents and add common questions, policies, or other business information to the knowledge base. You can update those materials as your business changes.'],
  ['How do I add an agent to my website?', 'Create a website deployment for your configured agent and add its embed snippet to your site. The deployment connects the website chat to your agent.'],
  ['Can I customize my agent?', 'Yes. You can configure its role, tone, and instructions, choose the knowledge it uses, and customize the website chat presentation.'],
  ['What actions can an agent take?', 'An agent can use the tools available to its configuration, such as restaurant reservations or clinic appointments. The available actions depend on your setup and integrations.'],
  ['How much does Agentify cost?', 'Free, Pro, and Business are preview plan names. Pricing and plan details have yet to be published.'],
];
