/**
 * Hook for managing submodel form state with React Hook Form and Zod validation.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useForm, UseFormReturn, type Resolver } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import type { SubmodelUISchema, UIElementSchema } from '../types/ui-schema';
import type { SubmodelFormData, ElementFormData } from '../types/aas-elements';
import {
  getTemplateSchema,
  validateFormData,
  exportAsAasx,
  exportAsJson,
  exportAsPdf,
  checkConformanceForTemplate,
  type ConformanceCheckResult,
  type AasxExportFormat,
  type JsonExportFormat,
} from '../services/api';
import { getListItemBounds, isRequired, parseCardinality } from '../types/aas-elements';
import { sourceOf } from '../utils/listItems';
import { alternativeGroups, entered, selection } from '../utils/alternatives';
import { inheritDraftLists } from '../utils/draftLists';
import { booleanAnswer } from '../utils/booleanField';
import { newInstanceId } from '../utils/instance-id';
import { usePackageFiles, type PackageFiles } from './usePackageFiles';
import { useDraftAutoSave, type DraftInfo } from './useDraftAutoSave';
import { limitError, requirementError } from '../utils/fieldRequirements';
import { exactNumber, isWideInteger } from '../utils/exactNumbers';

interface UseSubmodelFormOptions {
  /** Template name to load */
  templateName?: string;
  /** Template status to load */
  templateStatus?: 'published' | 'deprecated';
  /** Template version to load */
  templateVersion?: string | null;
  /** Legacy directory pickers can lack identity metadata when the index is off. */
  allowUnindexedVersion?: boolean;
  /** Pre-loaded schema (skip API call) */
  initialSchema?: SubmodelUISchema;
  /** Called when form is submitted successfully */
  onSubmit?: (data: SubmodelFormData) => void;
}

interface UseSubmodelFormReturn {
  packageFiles: PackageFiles;
  /** The UI schema */
  schema: SubmodelUISchema | null;
  templateExport: boolean;
  /** React Hook Form instance */
  form: UseFormReturn<SubmodelFormData>;
  /** Loading state */
  loading: boolean;
  /** Error message */
  error: string | null;
  /** Validation state */
  validating: boolean;
  /** Validation result */
  validationResult: { valid: boolean; errors: string[]; warnings: string[] } | null;
  /** Draft auto-save info */
  draftInfo: DraftInfo | null;
  /** Use a verified revision without fetching a second, possibly different schema. */
  activateRevision: (target: SubmodelUISchema, data: SubmodelFormData) => void;
  /** Load or reload schema */
  loadSchema: (
    templateName: string,
    status?: 'published' | 'deprecated',
    version?: string | null
  ) => Promise<void>;
  /** Validate the form */
  validate: () => Promise<boolean>;
  /** Export as AASX */
  exportAasx: (filename?: string, format?: AasxExportFormat) => Promise<void>;
  /** Export as JSON */
  exportJson: (filename?: string, format?: JsonExportFormat) => Promise<void>;
  /** Export as PDF */
  exportPdf: (filename?: string) => Promise<void>;
  /** Verify export without downloading */
  verifyExport: (format?: AasxExportFormat) => Promise<void>;
  /** Whether conformance verification is running */
  conformanceChecking: boolean;
  /** Last conformance check result */
  conformanceResult: ConformanceCheckResult | null;
  /** Reset form to default values */
  resetForm: () => void;
  /** Recover draft data */
  recoverDraft: () => Promise<boolean>;
  /** Dismiss/clear saved draft */
  dismissDraft: () => Promise<boolean>;
  saveDraft: () => Promise<boolean>;
  downloadDraft: () => void;
}

const INTEGER_TYPE = /(int|integer|long|short|byte)(['>]*)$/;

/**
 * Zod schema for an integer value.
 *
 * Zod's own integer stops at 2^53 - 1, the last integer a JavaScript number
 * holds exactly, so it would refuse a valid xs:long or xs:unsignedLong. A
 * wider whole number passes as typed. The limits of its type are checked
 * digit by digit with the other requirements, and again by the server.
 */
function integerSchema(): z.ZodTypeAny {
  const ordinary = z.coerce.number().int();
  return z.unknown().superRefine((value, ctx) => {
    if (isWideInteger(value)) return;
    // Past 2^53 a JavaScript number has no digits after the point left, so a
    // fraction of any size is judged as the fraction it is.
    const fraction = exactNumber(value)?.fraction ? 0.5 : value;
    const result = ordinary.safeParse(fraction);
    if (result.success) return;
    for (const issue of result.error.issues) {
      ctx.addIssue({ code: 'custom', message: issue.message });
    }
  });
}

/**
 * Zod schema for an element, including the further occurrences of a
 * repeatable element. Each occurrence is validated like the element itself.
 */
function generateZodSchema(element: UIElementSchema): z.ZodTypeAny {
  const elementSchema = generateSingleElementSchema(element);
  if (!element.repeatable || !(elementSchema instanceof z.ZodObject)) {
    return elementSchema;
  }
  const { min, max } = parseCardinality(element.cardinality);
  let more = z.array(elementSchema);
  if (max !== undefined) more = more.max(Math.max(0, max - 1));
  return elementSchema.extend({
    occurrences: min > 1
      ? more.min(min - 1, `Provide at least ${min} entries in total.`)
      : more.optional(),
  });
}

/** Validate choices among siblings, also for each collection inside a list. */
function siblingSchema(siblings: UIElementSchema[]) {
  const groups = alternativeGroups(siblings);
  const fields: Record<string, z.ZodTypeAny> = {};
  for (const item of siblings) {
    const field = generateZodSchema(item);
    if (!item.eitherOr || !groups.has(item.eitherOr)) {
      fields[item.idShort] = field;
      continue;
    }
    // Preserve explicit clears. Removing an empty object here could restore
    // a source example when the service hydrates a sparse draft.
    const empty = z.custom<ElementFormData>(data =>
      !!data && typeof data === 'object' && !Array.isArray(data) &&
      !entered(item, data as ElementFormData)
    );
    const once = z.unknown().refine(
      data => !(data as ElementFormData | undefined)?.occurrences?.length,
      'Only one occurrence is allowed in this group.'
    );
    fields[item.idShort] = once.pipe(z.union([empty, field])).optional();
  }

  const shape = z.object(fields);
  if (!groups.size) return shape;
  return shape.superRefine((children, ctx) => {
    for (const members of groups.values()) {
      const { active, valid } = selection(members, children as Record<string, ElementFormData>);
      if (!valid) {
        ctx.addIssue({
          code: 'custom',
          path: [(active[0] ?? members[0]).idShort],
          message: `Provide exactly one alternative from this group (${members.map(m => m.idShort).join(', ')}).`,
        });
      }
    }
  });
}

/**
 * Generate Zod schema for one occurrence of a UI element.
 */
function generateSingleElementSchema(element: UIElementSchema): z.ZodTypeAny {
  const required = isRequired(element.cardinality);
  const withSemanticFields = <T extends z.ZodRawShape>(schema: z.ZodObject<T>) =>
    schema.extend({
      semanticId: z.string().optional().nullable(),
      valueId: z.string().optional().nullable(),
      semanticIdListElement: z.string().optional().nullable(),
    });

  switch (element.modelType) {
    case 'Property': {
      let propSchema: z.ZodTypeAny;
      const valueType = (element.valueType || 'xs:string').toLowerCase();

      if (INTEGER_TYPE.test(valueType)) {
        propSchema = integerSchema();
      } else if (
        valueType.includes('float') ||
        valueType.includes('double') ||
        valueType.includes('decimal')
      ) {
        propSchema = z.coerce.number();
      } else if (valueType.includes('bool')) {
        propSchema = z.preprocess(
          input => input === '' && !required ? undefined : booleanAnswer(input),
          required ? z.boolean() : z.boolean().optional()
        );
      } else {
        propSchema = z.string();
      }

      const valueSchema =
        required && propSchema instanceof z.ZodString
          ? propSchema.min(1, 'This field is required by the template')
          : propSchema;

      // Requirements the template declares for the value (enumeration,
      // pattern, range) are checked on the raw input before type coercion.
      const requirements = z.unknown().superRefine((raw, ctx) => {
        // A blank number must not become a supplied zero during coercion.
        if (required && (raw == null || (typeof raw === 'string' && !raw.trim()))) {
          ctx.addIssue({ code: 'custom', message: 'This field is required by the template' });
          return;
        }
        const message = requirementError(element, raw);
        if (message) {
          ctx.addIssue({ code: 'custom', message });
        }
      });

      return withSemanticFields(
        z.object({
          value: requirements.pipe(
            required ? valueSchema : valueSchema.optional().nullable()
          ),
        })
      );
    }

    case 'MultiLanguageProperty': {
      const requiredLanguages = element.requiredLanguages ?? [];
      const baseLanguage = (lang: string) => lang.toLowerCase().split('-')[0];
      const hasText = (value: Record<string, string>) =>
        Object.values(value).some((entry) => (entry ?? '').trim().length > 0);
      const missingLanguages = (value: Record<string, string>) => {
        const provided = new Set(
          Object.entries(value)
            .filter(([, text]) => (text ?? '').trim().length > 0)
            .map(([lang]) => baseLanguage(lang))
        );
        return requiredLanguages.filter((lang) => !provided.has(baseLanguage(lang)));
      };
      const withRequiredLanguages = (schema: z.ZodType<Record<string, string>>) =>
        requiredLanguages.length === 0
          ? schema
          : schema.superRefine((value, ctx) => {
              if (!value || !hasText(value)) return;
              const missing = missingLanguages(value);
              if (missing.length > 0) {
                ctx.addIssue({
                  code: 'custom',
                  message: `The template requires a translation for: ${missing.join(', ')}`,
                });
              }
            });

      const translationsSchema = z.record(z.string(), z.string());
      const valueSchema = z
        .record(z.string(), z.string())
        .refine((value) => hasText(value), {
          message: 'At least one translation is required',
        });
      return withSemanticFields(
        z.object({
          value: required
            ? withRequiredLanguages(valueSchema)
            : withRequiredLanguages(translationsSchema).optional(),
        })
      );
    }

    case 'SubmodelElementCollection': {
      return withSemanticFields(
        z.object({
          elements: siblingSchema(element.elements ?? []),
        })
      );
    }

    case 'SubmodelElementList': {
      const template = element.itemTemplate ? generateZodSchema(element.itemTemplate) : z.any();
      const originals = (element.items ?? []).map(generateZodSchema);
      const { min: minItems, max: maxItems } = getListItemBounds(element);
      const rows = z.array(z.looseObject({
        sourceItem: z.union([z.number().int().nonnegative(), z.literal('new')]).optional(),
      })).min(minItems);
      const itemsSchema = (maxItems ? rows.max(maxItems) : rows).superRefine((items, ctx) => {
        const filledMinimum = getListItemBounds(element, true).min;
        if (minItems === 0 && items.length > 0 && items.length < filledMinimum) {
          ctx.addIssue({
            code: 'custom',
            message: `Provide at least ${filledMinimum} items or clear this list.`,
          });
        }
        const used = new Set<number>();
        items.forEach((item, index) => {
          const source = sourceOf(item, index, originals.length);
          if (source !== 'new') {
            if (source >= originals.length || used.has(source)) {
              ctx.addIssue({ code: 'custom', path: [index], message: 'Invalid or repeated source row' });
              return;
            }
            used.add(source);
          }
          const result = (source === 'new' ? template : originals[source]).safeParse(item);
          if (!result.success) {
            for (const issue of result.error.issues) {
              ctx.addIssue({ code: 'custom', path: [index, ...issue.path], message: issue.message });
            }
          }
        });
      });
      return withSemanticFields(
        z.object({
          items: itemsSchema,
          semanticIdListElement: z.string().optional().nullable(),
        })
      );
    }

    case 'File': {
      return withSemanticFields(
        z.object({
          value: required ? z.string().min(1) : z.string().optional(),
          contentType: z.string().optional(),
        })
      );
    }

    case 'Blob': {
      return withSemanticFields(
        z.object({
          value: required ? z.string().min(1) : z.string().optional().nullable(),
          contentType: z.string().optional(),
          valueEncoding: z.string().optional(),
        })
      );
    }

    case 'Range': {
      const valueType = (element.valueType || 'xs:double').toLowerCase();
      const numSchema = INTEGER_TYPE.test(valueType) ? integerSchema() : z.coerce.number();
      // Each end is held to the limits of the value type, as the server does.
      const withinLimits = z.unknown().superRefine((raw, ctx) => {
        const message = limitError(element, raw);
        if (message) {
          ctx.addIssue({ code: 'custom', message });
        }
      });
      const end = withinLimits.pipe(required ? numSchema : numSchema.optional().nullable());

      return withSemanticFields(z.object({ min: end, max: end }));
    }

    case 'ReferenceElement': {
      return withSemanticFields(
        z.object({
          value: required ? z.string().min(1) : z.string().optional(),
        })
      );
    }

    case 'Entity': {
      return withSemanticFields(
        z.object({
          globalAssetId: z.string().optional(),
          statements: siblingSchema(element.statements ?? []),
        })
      );
    }

    case 'RelationshipElement': {
      return withSemanticFields(
        z.object({
          first: required ? z.string().min(1) : z.string().optional().nullable(),
          second: required ? z.string().min(1) : z.string().optional().nullable(),
        })
      );
    }

    case 'AnnotatedRelationshipElement': {
      return withSemanticFields(
        z.object({
          first: required ? z.string().min(1) : z.string().optional().nullable(),
          second: required ? z.string().min(1) : z.string().optional().nullable(),
          annotations: z.array(z.any()).optional(),
        })
      );
    }

    case 'Capability':
      return withSemanticFields(
        z.object({
          capability: z.strictObject({
            displayName: z.record(z.string(), z.string()).optional(),
            description: z.record(z.string(), z.string()).optional(),
          }).optional(),
          value: z.literal('').nullish(),
        })
      );

    case 'BasicEventElement':
      return withSemanticFields(
        z.object({
          event: z.strictObject({
            direction: z.enum(['input', 'output']).optional(),
            state: z.enum(['on', 'off']).optional(),
            messageTopic: z.string().optional(),
            minInterval: z.string().optional(),
            maxInterval: z.string().optional(),
          }).optional(),
          value: z.literal('').nullish(),
        })
      );

    default:
      return withSemanticFields(z.object({ value: z.any().optional() }));
  }
}

/** Upgrade a legacy draft once. Never replace an identifier entered by the author. */
function withInstanceIdentity(schema: SubmodelUISchema | null, data: SubmodelFormData): SubmodelFormData {
  // Imported drafts only carry model fields. File selection requires a new
  // explicit browser action for this session.
  const fields = { elements: data.elements, ...(data.metadata ? { metadata: data.metadata } : {}) };
  if (!schema?.instanceIdentity) return fields;
  const metadata = data.metadata ?? {};
  return {
    ...fields,
    metadata: {
      ...metadata,
      aasId: metadata.aasId ?? newInstanceId(),
      globalAssetId: metadata.globalAssetId ?? newInstanceId(),
      submodelId: metadata.submodelId ?? newInstanceId(),
      assetKind: metadata.assetKind ?? 'Instance',
    },
  };
}

/** Only a template served with an explicit mode can retain its original ID by default. */
function isTemplateExport(schema: SubmodelUISchema | null): boolean {
  return schema?.kind === 'Template' && schema.instanceIdentity === false;
}

function restoreForm(schema: SubmodelUISchema | null, data: SubmodelFormData): SubmodelFormData {
  const restored = withInstanceIdentity(schema, data);
  if (!schema) return restored;
  return {
    ...restored,
    elements: inheritDraftLists(schema.elements, restored.elements, generateElementDefaults),
  };
}

/**
 * Generate default values from UI schema.
 */
function generateDefaultValues(schema: SubmodelUISchema): SubmodelFormData {
  const elements: Record<string, ElementFormData> = {};

  for (const element of schema.elements) {
    elements[element.idShort] = generateElementDefaults(element);
  }

  const keepTemplate = isTemplateExport(schema);
  return withInstanceIdentity(schema, {
    elements,
    metadata: {
      idShort: schema.idShort ?? '',
      // A template keeps its own ID until the author explicitly requests a copy.
      submodelId: keepTemplate ? schema.submodelId : newInstanceId(),
      administration: {
        version: schema.administration?.version ?? '',
        revision: schema.administration?.revision ?? '',
        templateId: schema.administration?.templateId || (keepTemplate ? '' : schema.submodelId),
      },
    },
  });
}

/**
 * Generate default value for a single element.
 */
function generateElementDefaults(element: UIElementSchema): ElementFormData {
  const withSemanticDefaults = (defaults: ElementFormData): ElementFormData => ({
    ...defaults,
    semanticId: element.semanticId ?? null,
    valueId: element.valueId ?? null,
    semanticIdListElement: element.semanticIdListElement ?? null,
  });

  switch (element.modelType) {
    case 'Property':
      return withSemanticDefaults({ value: element.value ?? '' });

    case 'MultiLanguageProperty':
      return withSemanticDefaults({
        value: (element.value as Record<string, string>) ?? {},
      });

    case 'SubmodelElementCollection': {
      const childElements: Record<string, ElementFormData> = {};
      for (const child of element.elements || []) {
        childElements[child.idShort] = generateElementDefaults(child);
      }
      return withSemanticDefaults({ elements: childElements });
    }

    case 'SubmodelElementList': {
      const items: ElementFormData[] = [];
      for (const [sourceItem, item] of (element.items ?? []).entries()) {
        items.push({ ...generateElementDefaults(item), sourceItem });
      }
      return withSemanticDefaults({
        items,
        semanticIdListElement: element.semanticIdListElement ?? null,
      });
    }

    case 'File':
      return withSemanticDefaults({
        value: element.value ?? '',
        contentType: element.contentType ?? '',
      });

    case 'Blob':
      return withSemanticDefaults({
        value: element.value ?? '',
        contentType: element.contentType ?? 'application/octet-stream',
        valueEncoding: element.valueEncoding ?? 'utf-8',
      });

    case 'Range':
      return withSemanticDefaults({
        min: element.min ?? '',
        max: element.max ?? '',
      });

    case 'ReferenceElement':
      return withSemanticDefaults({ value: element.value ?? '' });

    case 'Entity': {
      const statements: Record<string, ElementFormData> = {};
      for (const stmt of element.statements || []) {
        statements[stmt.idShort] = generateElementDefaults(stmt);
      }
      return withSemanticDefaults({
        globalAssetId: element.globalAssetId ?? '',
        statements,
      });
    }

    case 'RelationshipElement':
      return withSemanticDefaults({
        first: element.first ?? '',
        second: element.second ?? '',
      });

    case 'AnnotatedRelationshipElement':
      return withSemanticDefaults({
        first: element.first ?? '',
        second: element.second ?? '',
        annotations: (element.annotations || []).map((annotation) =>
          generateElementDefaults(annotation)
        ),
      });

    case 'Capability':
    case 'BasicEventElement':
      return withSemanticDefaults({});

    default:
      return withSemanticDefaults({ value: element.value ?? '' });
  }
}

/**
 * Hook for managing submodel form with validation.
 */
export function useSubmodelForm(
  options: UseSubmodelFormOptions = {}
): UseSubmodelFormReturn {
  const {
    templateName, initialSchema, templateStatus, templateVersion, allowUnindexedVersion = false,
  } = options;

  const [schema, setSchema] = useState<SubmodelUISchema | null>(
    initialSchema || null
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [validating, setValidating] = useState(false);
  const [conformanceChecking, setConformanceChecking] = useState(false);
  const [conformanceResult, setConformanceResult] =
    useState<ConformanceCheckResult | null>(null);
  const [validationResult, setValidationResult] = useState<{
    valid: boolean;
    errors: string[];
    warnings: string[];
  } | null>(null);

  // Generate Zod schema from UI schema
  const zodSchema = useMemo(() => {
    if (!schema) return z.object({ elements: z.record(z.string(), z.any()) });

    return z.object({
      elements: siblingSchema(schema.elements),
      metadata: z
        .object({
          idShort: z.string().optional(),
          submodelId: z.string().optional(),
          aasId: z.string().optional(),
          globalAssetId: z.string().optional(),
          assetKind: z.enum(['Instance', 'Type', 'Role', 'NotApplicable']).optional(),
          confirmSpecificAssetIds: z.boolean().optional(),
          conceptSelections: z.record(z.string(), z.string()).optional(),
          acceptTextListsFor: z.string().optional(),
          acceptThumbnailTypeFor: z.string().optional(),
          sharedMtpLink: z.strictObject({
            templateSha256: z.string(),
            companionId: z.string(),
            href: z.string(),
          }).optional(),
          administration: z
            .object({
              version: z.string().optional(),
              revision: z.string().optional(),
              templateId: z.string().optional(),
            })
            .optional(),
        })
        .optional(),
    });
  }, [schema]);

  // Generate default values
  const defaultValues = useMemo(() => {
    if (!schema) return { elements: {} };
    return generateDefaultValues(schema);
  }, [schema]);

  // Initialize form
  const resolver = zodResolver(
    zodSchema
  ) as unknown as Resolver<SubmodelFormData, unknown, SubmodelFormData>;
  const form = useForm<SubmodelFormData, unknown, SubmodelFormData>({
    resolver,
    defaultValues,
    mode: 'onBlur',
  });

  const revision = useRef(0);
  const invalidate = useCallback(() => {
    revision.current++;
    setValidationResult(null);
    setConformanceResult(null);
  }, []);

  // A saved revision can reuse the current schema object. Keep that exact
  // object for verified file transfers, and reset even when only the data changed.
  const [draftActivation, setDraftActivation] = useState(0);
  const packageFiles = usePackageFiles(form, schema, {
    name: templateName, status: templateStatus, version: templateVersion, draftActivation,
  }, invalidate);
  const { clear: clearFiles, prepare: preparePackage } = packageFiles;

  const restoreDraft = useCallback((data: SubmodelFormData) => {
    clearFiles();
    form.reset(restoreForm(schema, data), { keepDirty: false });
    setValidationResult(null);
    setConformanceResult(null);
  }, [form, schema, clearFiles]);

  const { draftInfo, saveDraft, recoverDraft, dismissDraft, downloadDraft } = useDraftAutoSave(form, {
    templateName: templateName ?? '',
    templateVersion,
    templateSha256: schema?.templateSha256,
    enabled: !!templateName && !!schema && !loading && !error,
    onRecover: restoreDraft,
  });

  // A slow response for an earlier release must not replace the selected schema.
  const schemaRequest = useRef(0);
  const loadSchema = useCallback(
    async (
      name: string,
      status?: 'published' | 'deprecated',
      version?: string | null
    ) => {
      const request = ++schemaRequest.current;
      clearFiles();
      setLoading(true);
      setError(null);
      try {
        const loadedSchema = await getTemplateSchema(name, status, version);
        if (request !== schemaRequest.current) return;
        const source = loadedSchema.template;
        const matches = source
          ? source.version === version && source.name === name && (!status || source.status === status)
          : allowUnindexedVersion;
        if (version && !matches) {
          throw new Error('The editor could not confirm the requested release. Choose a template again.');
        }
        setSchema(loadedSchema);
      } catch (err) {
        if (request !== schemaRequest.current) return;
        setSchema(null);
        const message = err instanceof Error ? err.message : 'Failed to load schema';
        setError(message);
      } finally {
        if (request === schemaRequest.current) setLoading(false);
      }
    },
    [allowUnindexedVersion, clearFiles]
  );

  const prepared = useRef<{ target: SubmodelUISchema; data: SubmodelFormData } | null>(null);
  const activateRevision = useCallback((target: SubmodelUISchema, data: SubmodelFormData) => {
    ++schemaRequest.current;
    prepared.current = { target, data };
    setError(null);
    setLoading(false);
    setSchema(target);
    setDraftActivation(value => value + 1);
  }, []);

  // Load on mount if templateName provided
  useEffect(() => {
    const pending = prepared.current?.target.template;
    if (pending && pending.name === templateName && pending.version === templateVersion &&
        pending.status === templateStatus) return;
    if (templateName && !initialSchema) {
      loadSchema(templateName, templateStatus, templateVersion);
    }
  }, [templateName, initialSchema, loadSchema, templateStatus, templateVersion]);

  // Reset form when schema changes
  useEffect(() => {
    if (schema) {
      const revision = prepared.current;
      prepared.current = null;
      setConformanceResult(null);
      setValidationResult(null);
      form.reset(revision?.target === schema
        ? restoreForm(schema, revision.data)
        : generateDefaultValues(schema));
    }
  }, [schema, form, draftActivation]);

  // The package behind a version may change between editing and submitting.
  // Keep the precondition out of saved business values and migration drafts.
  const submission = useCallback((): SubmodelFormData => {
    const data = form.getValues();
    const digest = schema?.templateSha256;
    if (data.templateSha256 !== undefined && data.templateSha256 !== digest) {
      throw new Error('This draft belongs to a different source package. Reopen its template.');
    }
    return digest ? { ...data, templateSha256: digest } : data;
  }, [form, schema]);

  // Only the latest check of the current draft may authorize a download.
  const validationRequest = useRef(0);
  const validate = useCallback(async (): Promise<boolean> => {
    if (!schema || !templateName) return false;

    const request = ++validationRequest.current;
    const checkedRevision = revision.current;
    const sourceRequest = schemaRequest.current;
    const current = () => request === validationRequest.current
      && checkedRevision === revision.current && sourceRequest === schemaRequest.current;
    setValidating(true);
    setValidationResult(null);
    try {
      const formData = submission();
      const result = await validateFormData(
        templateName,
        formData,
        templateStatus,
        templateVersion
      );

      if (!current()) return false;
      setValidationResult({
        valid: result.valid,
        errors: result.errors.map((e) => `${e.field}: ${e.message}`),
        warnings: result.warnings.map((w) => `${w.field}: ${w.message}`),
      });

      return result.valid;
    } catch (err) {
      // A refused request must leave editing and local draft recovery available.
      if (current()) {
        const message = err instanceof Error ? err.message : 'Validation failed';
        setValidationResult({ valid: false, errors: [message], warnings: [] });
      }
      return false;
    } finally {
      if (request === validationRequest.current) setValidating(false);
    }
  }, [schema, templateName, submission, templateStatus, templateVersion]);

  // A download must still belong to this draft after the entire response arrives.
  const guardDownload = useCallback(() => {
    const checkedRevision = revision.current;
    const sourceRequest = schemaRequest.current;
    return () => {
      if (checkedRevision !== revision.current || sourceRequest !== schemaRequest.current) {
        throw new Error('The form changed. Review it before downloading.');
      }
    };
  }, []);

  const handleExportAasx = useCallback(
    async (filename?: string, format: AasxExportFormat = 'aasx') => {
      if (!templateName) throw new Error('No template loaded');
      const assertCurrent = guardDownload();
      const formData = await preparePackage(submission());
      assertCurrent();
      await exportAsAasx(
        templateName,
        formData,
        filename,
        templateStatus,
        templateVersion,
        format,
        assertCurrent
      );
    },
    [templateName, submission, templateStatus, templateVersion, preparePackage, guardDownload]
  );

  const handleExportJson = useCallback(
    async (filename?: string, format: JsonExportFormat = 'json') => {
      if (!templateName) throw new Error('No template loaded');
      const formData = submission();
      await exportAsJson(
        templateName,
        formData,
        filename,
        templateStatus,
        templateVersion,
        format,
        guardDownload()
      );
    },
    [templateName, submission, templateStatus, templateVersion, guardDownload]
  );

  const handleExportPdf = useCallback(
    async (filename?: string) => {
      if (!templateName) throw new Error('No template loaded');
      const formData = submission();
      await exportAsPdf(
        templateName,
        formData,
        filename,
        templateStatus,
        templateVersion,
        guardDownload()
      );
    },
    [templateName, submission, templateStatus, templateVersion, guardDownload]
  );

  // A result belongs to one exact revision, even if a response arrives
  // after another edit, a reset or a new template selection.
  useEffect(() => {
    const draftRevision = revision;
    invalidate();
    const subscription = form.watch(invalidate);
    return () => {
      subscription.unsubscribe();
      draftRevision.current++;
    };
  }, [form, schema, invalidate]);

  const conformanceRequest = useRef(0);
  const handleVerifyExport = useCallback(async (format: AasxExportFormat = 'aasx') => {
    if (!templateName) throw new Error('No template loaded');
    const request = ++conformanceRequest.current;
    const checkedRevision = revision.current;
    const sourceRequest = schemaRequest.current;
    const current = () => request === conformanceRequest.current
      && checkedRevision === revision.current && sourceRequest === schemaRequest.current;
    setConformanceChecking(true);
    setConformanceResult(null);
    try {
      const formData = await preparePackage(submission());
      if (!current()) return;
      const result = await checkConformanceForTemplate(
        templateName,
        formData,
        format,
        templateStatus,
        templateVersion
      );
      if (current()) setConformanceResult(result);
    } catch (err) {
      if (current()) throw err;
    } finally {
      if (request === conformanceRequest.current) setConformanceChecking(false);
    }
  }, [templateName, submission, templateStatus, templateVersion, preparePackage]);

  // Reset form
  const resetForm = useCallback(() => {
    if (schema) {
      const newDefaults = generateDefaultValues(schema);
      clearFiles();
      form.reset(newDefaults);
      setValidationResult(null);
    }
  }, [schema, form, clearFiles]);

  return {
    packageFiles,
    schema,
    templateExport: isTemplateExport(schema),
    form,
    loading,
    error,
    validating,
    validationResult,
    draftInfo,
    activateRevision,
    loadSchema,
    validate,
    exportAasx: handleExportAasx,
    exportJson: handleExportJson,
    exportPdf: handleExportPdf,
    verifyExport: handleVerifyExport,
    conformanceChecking,
    conformanceResult,
    resetForm,
    saveDraft,
    recoverDraft,
    dismissDraft,
    downloadDraft,
  };
}

export default useSubmodelForm;
