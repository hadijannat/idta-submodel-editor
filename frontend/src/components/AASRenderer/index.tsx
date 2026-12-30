/**
 * Main recursive AASRenderer component.
 *
 * This component interprets the UI schema and renders appropriate
 * form fields for each SubmodelElement type.
 */

import React from 'react';
import type { UIElementSchema } from '../../types/ui-schema';
import { isRequired } from '../../types/aas-elements';
import { elementLabel } from '../../utils/fieldRequirements';
import PropertyField from './PropertyField';
import CollectionField from './CollectionField';
import ListField from './ListField';
import MultiLangField from './MultiLangField';
import FileField from './FileField';
import BlobField from './BlobField';
import RangeField from './RangeField';
import ReferenceField from './ReferenceField';
import ElementOccurrences from './ElementOccurrences';
import DeclarationField from './DeclarationField';

function OperationVariables({ schema }: { schema: UIElementSchema }) {
  const groups = [
    ['Inputs', schema.inputVariables],
    ['Outputs', schema.outputVariables],
    ['Inputs and outputs', schema.inoutputVariables],
  ] as const;

  return (
    <div className="aas-help-text" style={{ overflowWrap: 'anywhere' }}>
      {groups.map(([label, fields]) =>
        fields?.length ? (
          <div key={label}>
            <strong>{label}</strong>
            <ul aria-label={`${label} for ${schema.idShort}`}>
              {fields.map((field) => (
                <li key={field.idShort}>
                  <code>{field.idShort}</code> · {field.modelType}
                  {field.valueType && ` · ${field.valueType}`}
                </li>
              ))}
            </ul>
          </div>
        ) : null
      )}
      <p>Use your AAS server or execution environment to invoke this operation.</p>
    </div>
  );
}

interface AASRendererProps {
  /** Element schema to render */
  schema: UIElementSchema;
  /** Form path for the element (e.g., "elements.ManufacturerName") */
  path: string;
  /** Current nesting depth (for styling) */
  depth?: number;
  /**
   * Set for a further occurrence of a repeatable element, which must not
   * offer occurrences of its own: all of them belong to the first one.
   */
  isOccurrence?: boolean;
}

/**
 * A self-managed entity is identified by its asset ID, so the ID is part of
 * what the user has to enter (AAS constraint AASd-014).
 */
function isSelfManagedEntity(schema: UIElementSchema): boolean {
  return (schema.entityType ?? '').toLowerCase().replace(/_/g, '').includes('self');
}

/**
 * Recursive renderer for SubmodelElements.
 *
 * Renders the appropriate field component based on the element's modelType.
 * For nested elements (SMC, SML, Entity), it recursively renders children.
 */
export const AASRenderer: React.FC<AASRendererProps> = ({
  schema,
  path,
  depth = 0,
  isOccurrence = false,
}) => {
  const getLabel = () => elementLabel(schema);
  const required = isRequired(schema.cardinality);

  const renderElement = () => {
    switch (schema.modelType) {
      case 'Property':
        return (
          <PropertyField
            path={`${path}.value`}
            schema={schema}
            label={getLabel()}
            required={required}
          />
        );

      case 'SubmodelElementCollection':
        return (
          <CollectionField path={path} schema={schema} depth={depth}>
            {schema.elements?.map((childSchema) => (
              <AASRenderer
                key={childSchema.idShort}
                schema={childSchema}
                path={`${path}.elements.${childSchema.idShort}`}
                depth={depth + 1}
              />
            ))}
          </CollectionField>
        );

      case 'SubmodelElementList':
        return (
          <ListField
            path={path}
            schema={schema}
            depth={depth}
            renderItem={(itemPath, index, itemSchema) => (
              <AASRenderer
                key={index}
                schema={itemSchema}
                path={itemPath}
                depth={depth + 1}
              />
            )}
          />
        );

      case 'MultiLanguageProperty':
        return (
          <MultiLangField
            path={`${path}.value`}
            schema={schema}
            label={getLabel()}
            required={required}
          />
        );

      case 'File':
        return (
          <FileField
            path={path}
            schema={schema}
            label={getLabel()}
            required={required}
          />
        );

      case 'Range':
        return (
          <RangeField
            path={path}
            schema={schema}
            label={getLabel()}
            required={required}
          />
        );

      case 'ReferenceElement':
        return (
          <ReferenceField
            path={`${path}.value`}
            schema={schema}
            label={getLabel()}
            required={required}
          />
        );

      case 'Entity':
        return (
          <CollectionField
            path={path}
            schema={schema}
            depth={depth}
            title={`${getLabel()} (Entity)`}
          >
            {schema.globalAssetId !== undefined && (
              <PropertyField
                path={`${path}.globalAssetId`}
                schema={{
                  ...schema,
                  modelType: 'Property',
                  valueType: 'xs:string',
                  idShort: 'globalAssetId',
                }}
                label="Global Asset ID"
                required={required && isSelfManagedEntity(schema)}
                showSemantic={false}
              />
            )}
            {schema.statements?.map((stmtSchema) => (
              <AASRenderer
                key={stmtSchema.idShort}
                schema={stmtSchema}
                path={`${path}.statements.${stmtSchema.idShort}`}
                depth={depth + 1}
              />
            ))}
          </CollectionField>
        );

      case 'Blob':
        return (
          <BlobField
            path={path}
            schema={schema}
            label={getLabel()}
            required={required}
          />
        );

      case 'RelationshipElement':
        return (
          <div className="aas-element aas-relationship">
            <label className="aas-label">{getLabel()}</label>
            <div className="aas-relationship-fields">
              <ReferenceField
                path={`${path}.first`}
                schema={schema}
                label="First"
                required={required}
                showSemantic={false}
              />
              <ReferenceField
                path={`${path}.second`}
                schema={schema}
                label="Second"
                required={required}
                showSemantic={false}
              />
            </div>
          </div>
        );

      case 'AnnotatedRelationshipElement':
        return (
          <div className="aas-element aas-relationship">
            <label className="aas-label">{getLabel()}</label>
            <div className="aas-relationship-fields">
              <ReferenceField
                path={`${path}.first`}
                schema={schema}
                label="First"
                required={required}
                showSemantic={false}
              />
              <ReferenceField
                path={`${path}.second`}
                schema={schema}
                label="Second"
                required={required}
                showSemantic={false}
              />
            </div>
            {(schema.annotations?.length ?? 0) > 0 && (
              <div className="aas-relationship-annotations">
                <p className="aas-help-text">Annotations</p>
                {schema.annotations?.map((annotationSchema, index) => (
                  <AASRenderer
                    key={`${annotationSchema.idShort}-${index}`}
                    schema={annotationSchema}
                    path={`${path}.annotations.${index}`}
                    depth={depth + 1}
                  />
                ))}
              </div>
            )}
          </div>
        );

      case 'Capability':
      case 'BasicEventElement':
        return <DeclarationField path={path} schema={schema} label={getLabel()} />;

      case 'SubmodelElement':
      case 'Operation':
        return (
          <div className="aas-element aas-readonly">
            <span className="aas-label">{getLabel()}</span>
            <span className="aas-unsupported">
              {schema.modelType} is read-only
            </span>
            {schema.modelType === 'Operation' && <OperationVariables schema={schema} />}
          </div>
        );

      default:
        return (
          <div className="aas-element aas-unknown">
            <label className="aas-label">{getLabel()}</label>
            <span className="aas-warning">
              Unsupported element type: {schema.modelType}
            </span>
          </div>
        );
    }
  };

  return (
    <div
      className={`aas-renderer aas-depth-${depth}`}
      data-model-type={schema.modelType}
      data-id-short={schema.idShort}
    >
      {renderElement()}
      {schema.repeatable && !isOccurrence && (
        <ElementOccurrences
          schema={schema}
          path={path}
          renderOccurrence={(occurrencePath) => (
            <AASRenderer
              schema={schema}
              path={occurrencePath}
              depth={depth}
              isOccurrence
            />
          )}
        />
      )}
    </div>
  );
};

export default AASRenderer;
