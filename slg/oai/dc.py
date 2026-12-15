"""Required OAI Dublin Core fallback, projected from the same EDM mapping."""
from xml.etree import ElementTree as ET

from .edm import serialize_edm
from .identifiers import object_uri
from .xml import element, qname

TERM_MAPPING = {'isPartOf': 'relation', 'temporal': 'date', 'medium': 'format',
                'spatial': 'coverage', 'extent': 'format'}


def serialize_dc(row, obj, request):
    root = ET.Element(qname('oai_dc', 'dc'), {
        qname('xsi', 'schemaLocation'): 'http://www.openarchives.org/OAI/2.0/oai_dc/ http://www.openarchives.org/OAI/2.0/oai_dc.xsd',
    })
    edm = serialize_edm(row, obj, request)
    # Simple DC has no contextual nodes. Keep their German labels and links.
    contexts = {node.get(qname('rdf', 'about')): node for node in edm}
    for child in edm.find(qname('edm', 'ProvidedCHO')):
        namespace, name = child.tag[1:].split('}')
        if child.tag == qname('edm', 'isRelatedTo'):
            element(root, 'dc', 'relation', child.get(qname('rdf', 'resource')))
            continue
        if namespace == 'http://purl.org/dc/terms/':
            name = TERM_MAPPING.get(name)
        elif namespace != 'http://purl.org/dc/elements/1.1/':
            continue
        if name:
            uri = child.get(qname('rdf', 'resource'))
            node = contexts.get(uri)
            if node is not None and name in ('creator', 'contributor', 'subject', 'coverage', 'format', 'type'):
                for field in node:
                    if field.tag == qname('skos', 'prefLabel') and field.get('{http://www.w3.org/XML/1998/namespace}lang') == 'de':
                        element(root, 'dc', name, field.text)
                    elif field.tag == qname('owl', 'sameAs'):
                        element(root, 'dc', name, field.get(qname('rdf', 'resource')))
                    elif field.tag == qname('edm', 'isRelatedTo'):
                        element(root, 'dc', 'relation', field.get(qname('rdf', 'resource')))
            element(root, 'dc', name, child.text or uri)
    element(root, 'dc', 'identifier', object_uri(request, obj.pk))
    return root
