/**
 * ListField component for rendering SubmodelElementList elements.
 *
 * Uses React Hook Form's useFieldArray for dynamic add/remove.
 * Conditionally uses virtualization for lists exceeding VIRTUALIZATION_THRESHOLD.
 */

import React, { useCallback } from 'react';
import { useFormContext, useFieldArray } from 'react-hook-form';
import type { UIElementSchema } from '../../types/ui-schema';
import { getListItemBounds } from '../../types/aas-elements';
import SemanticField from '../semantic/SemanticField';
import { VirtualizedList } from './VirtualizedList';
import { createDefaultItem } from './elementDefaults';
import { RowActionIcon } from './RowActionIcon';
import FieldGuidance from './FieldGuidance';
import { useFormOptions } from './FormOptionsContext';
import { sourceOf } from '../../utils/listItems';
import type { ElementFormData } from '../../types/aas-elements';
import { elementLabel } from '../../utils/fieldRequirements';

/** Threshold above which virtualization is enabled for performance */
const VIRTUALIZATION_THRESHOLD = 20;

interface ListFieldProps {
  /** Form path for the list */
  path: string;
  /** Element schema */
  schema: UIElementSchema;
  /** Current nesting depth */
  depth: number;
  /** Render function for list items */
  renderItem: (
    itemPath: string,
    index: number,
    itemSchema: UIElementSchema
  ) => React.ReactNode;
}

/**
 * Renders a dynamic list with add/remove functionality.
 * Uses virtualization for large lists (> VIRTUALIZATION_THRESHOLD items).
 */
export const ListField: React.FC<ListFieldProps> = ({
  path,
  schema,
  depth,
  renderItem,
}) => {
  const { control, getValues, setValue } = useFormContext();

  const { fields, append, remove, move } = useFieldArray({
    control,
    name: `${path}.items` as const,
  });

  const { showSemantic: semanticEnabled } = useFormOptions();
  const displayTitle = elementLabel(schema);
  const itemTemplate = schema.itemTemplate;
  const itemLabel = itemTemplate ? elementLabel(itemTemplate) : 'Item';
  const { min: minItems, max: maxItems } = getListItemBounds(schema);
  const requiredRows = getListItemBounds(schema, fields.length > 0).min;
  const canRemove = fields.length > minItems;
  const canAdd = maxItems === undefined || fields.length < maxItems;

  // Determine if virtualization should be used
  const useVirtualization = fields.length > VIRTUALIZATION_THRESHOLD;

  const handleAddItem = useCallback(() => {
    const newItem = createDefaultItem(itemTemplate || null);
    append({ ...newItem, sourceItem: 'new' });
  }, [itemTemplate, append]);

  // Older drafts have no source markers. Stamp them before the first
  // structural edit, while each row still has its original position.
  const markRows = useCallback(() => {
    const rows: ElementFormData[] = getValues(`${path}.items`) ?? [];
    rows.forEach((row, index) => {
      if (row.sourceItem == null) {
        setValue(
          `${path}.items.${index}.sourceItem`,
          sourceOf(row, index, schema.items?.length ?? 0)
        );
      }
    });
  }, [getValues, path, schema.items, setValue]);

  const handleRemoveItem = useCallback(
    (index: number) => {
      if (canRemove || fields.length > minItems) {
        markRows();
        remove(index);
      }
    },
    [canRemove, fields.length, minItems, remove, markRows]
  );

  const handleMoveUp = useCallback(
    (index: number) => {
      if (index > 0) {
        markRows();
        move(index, index - 1);
      }
    },
    [move, markRows]
  );

  const handleMoveDown = useCallback(
    (index: number) => {
      if (index < fields.length - 1) {
        markRows();
        move(index, index + 1);
      }
    },
    [move, fields.length, markRows]
  );

  // Get the effective item schema for rendering
  const getItemSchema = useCallback(
    (index: number): UIElementSchema => {
      // Use existing item schema if available
      const source = sourceOf(fields[index] as ElementFormData, index, schema.items?.length ?? 0);
      if (source !== 'new' && schema.items?.[source]) {
        return schema.items[source];
      }
      // Fall back to template
      if (itemTemplate) {
        return {
          ...itemTemplate,
          idShort: `${itemTemplate.idShort}_${index}`,
        };
      }
      // Default schema
      return {
        idShort: `item_${index}`,
        modelType: 'Property',
        semanticId: null,
        semanticLabel: null,
        description: null,
        qualifiers: [],
        cardinality: '[1]',
        category: null,
        valueType: 'xs:string',
        inputType: 'text',
      };
    },
    [schema.items, itemTemplate, fields]
  );

  // Unified render function for a single list item
  const renderListItem = useCallback(
    (field: { id: string }, index: number) => {
      const itemSchema = getItemSchema(index);
      return (
        <div key={field.id} className="aas-list-item" data-index={index}>
          <div className="aas-list-item-header">
            <span className="aas-list-item-index">
              {itemLabel === 'Item' ? 'Item' : itemLabel} {index + 1}
            </span>
            <div className="aas-list-item-actions">
              {schema.orderRelevant !== false && (
                <>
                  <button
                    type="button"
                    className="aas-btn aas-btn-icon"
                    onClick={() => handleMoveUp(index)}
                    disabled={index === 0}
                    aria-label="Move up"
                    title="Move up"
                  >
                    <RowActionIcon action="up" />
                  </button>
                  <button
                    type="button"
                    className="aas-btn aas-btn-icon"
                    onClick={() => handleMoveDown(index)}
                    disabled={index === fields.length - 1}
                    aria-label="Move down"
                    title="Move down"
                  >
                    <RowActionIcon action="down" />
                  </button>
                </>
              )}
              <button
                type="button"
                className="aas-btn aas-btn-icon aas-btn-danger"
                onClick={() => handleRemoveItem(index)}
                disabled={!canRemove && fields.length <= minItems}
                aria-label="Remove item"
                title="Remove item"
              >
                <RowActionIcon action="remove" />
              </button>
            </div>
          </div>
          <div className="aas-list-item-content">
            {renderItem(`${path}.items.${index}`, index, itemSchema)}
          </div>
        </div>
      );
    },
    [
      getItemSchema,
      schema.orderRelevant,
      handleMoveUp,
      handleMoveDown,
      handleRemoveItem,
      canRemove,
      fields.length,
      minItems,
      renderItem,
      path,
      itemLabel,
    ]
  );

  return (
    <div
      className={`aas-list aas-depth-${depth}`}
      data-id-short={schema.idShort}
      data-cardinality={schema.cardinality}
      data-required={minItems > 0 ? 'true' : 'false'}
    >
      <div className="aas-list-header">
        <span className="aas-list-title">{displayTitle}</span>
        <span className="aas-list-count">({fields.length} items)</span>
        {schema.idShort && schema.idShort !== displayTitle && (
          <code className="aas-id-short">{schema.idShort}</code>
        )}
        {schema.cardinality !== '[1]' && (
          <span className="aas-cardinality">{schema.cardinality}</span>
        )}
        {useVirtualization && (
          <span className="aas-virtualized-badge" title="Virtualized for performance">
            ⚡
          </span>
        )}
        <button
          type="button"
          className="aas-btn aas-btn-add"
          onClick={handleAddItem}
          disabled={!canAdd}
          aria-label="Add item"
        >
          + Add Item
        </button>
      </div>

      {!schema.items?.length &&
        (schema.typeValueListElement === 'SubmodelElement' || schema.typeValueListElement === 'DataElement') &&
        itemTemplate?.modelType === 'Property' && (
          <p>Adding a row makes this open list a list of text properties (xs:string) on export.</p>
        )}

      {semanticEnabled && (
        <SemanticField caption="List semantic" name={`${path}.semanticIdListElement`} given={schema.semanticIdListElement} elementType={schema.modelType} valueType={schema.valueTypeListElement} />
      )}

      <FieldGuidance schema={schema} path={path} hideExample />

      {fields.length < requiredRows && requiredRows > 1 && (
        <p role="status">
          Supply {requiredRows === maxItems ? '' : 'at least '}{requiredRows} items{minItems ? '.' : ' or clear this list.'}
        </p>
      )}
      <div className="aas-list-items">
        {fields.length === 0 ? (
          <div className="aas-list-empty">
            <p>No items. Click "Add Item" to add one.</p>
          </div>
        ) : useVirtualization ? (
          // Use virtualized rendering for large lists
          <VirtualizedList
            fields={fields}
            renderItem={renderListItem}
            className="aas-list-virtualized"
          />
        ) : (
          // Standard rendering for small lists
          fields.map((field, index) => renderListItem(field, index))
        )}
      </div>

    </div>
  );
};

export default ListField;
