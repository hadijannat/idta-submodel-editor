// SPDX-License-Identifier: MPL-2.0
export type Text = (en: string, de: string) => string;

export type StageName =
  'stored' | 'discoverable' | 'offered' | 'negotiated' | 'transferred' | 'verified' | 'withdrawn';
export type StageState =
  'none' | 'waiting' | 'reconciling' | 'confirmed' | 'failed' | 'lost' | 'replaced' | 'ended';

export interface Stage {
  stage: StageName;
  state: StageState;
  at?: number;
  operation?: string;
  attempt?: number;
  evidence?: Record<string, unknown> | null;
  /** The ended request a person may ask for again. */
  retry?: string;
}
export interface Revision {
  revision: string;
  stages: Stage[];
  current: boolean;
  canWithdraw: boolean;
}
export interface Terms {
  provider: string;
  recipient: string;
  policy: string;
}
export type ProposalState = 'proposed' | 'approved' | 'rejected' | 'carried out' | 'refused';
export interface Proposal {
  id: string;
  state: ProposalState;
  by: string;
  at: number;
  revision: string;
  shell: string;
  replaces: string | null;
  terms: Terms;
  product: {
    sha256: string;
    size: number;
    format: string;
    target: string;
    exceptions: unknown[];
  };
  order: { sha256: string };
  events: {
    event: ProposalState;
    by: string;
    at: number;
    reason?: string;
    operation?: string;
  }[];
}
export interface Overview {
  person: string;
  may: { propose: boolean; approve: boolean };
  terms: Terms;
  environment: string;
  connected: boolean;
  proposals: Proposal[];
  revisions: Revision[];
  /** How many newer and older revisions this page leaves out. */
  skipped: number;
  more: number;
}
