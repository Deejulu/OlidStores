"""Customer-facing help answers available to every chat audience."""

from core.chat_faq_matching import ChatFAQ as CustomerFAQ
from core.chat_faq_matching import answer_faq


CUSTOMER_FAQS = (
    CustomerFAQ(
        'How do I create a customer account?',
        ('create an account to shop', 'sign up as a customer', 'register to buy'),
        'Create an account at [Sign up](/accounts/signup/) and follow the form. '
        'Checkout requires you to be signed in.',
    ),
    CustomerFAQ(
        'Do I need to sign in before checkout?',
        ('need an account to checkout', 'checkout requires login', 'shop without signing in'),
        'Yes. Checkout requires a signed-in account. Sign in or create one at '
        '[Accounts](/accounts/login/) before continuing.',
    ),
    CustomerFAQ(
        'How do I sign in to my account?',
        ('log in to my account', 'login to shop', 'sign in to olid stores'),
        'Open [Sign in](/accounts/login/) and enter your account details. If you cannot '
        'remember your password, use the account recovery link on that page.',
    ),
    CustomerFAQ(
        'What should I do if I forgot my password?',
        ('forgot my password', 'reset a forgotten password', 'recover my account password'),
        'Start account recovery at [Password reset](/accounts/password-reset/) and follow '
        'the identity-check steps shown there.',
    ),
    CustomerFAQ(
        'How do I change my password while signed in?',
        ('change my account password', 'update my login password'),
        'Use [Change password](/accounts/password/change/) from your signed-in account.',
    ),
    CustomerFAQ(
        'Where can I update my profile information?',
        ('edit my profile', 'change my profile details', 'update account information'),
        'Open your [Profile](/accounts/profile/) to review and update the details available '
        'for your account.',
    ),
    CustomerFAQ(
        'Where do I manage my saved delivery addresses?',
        ('manage saved addresses', 'open my address book', 'view my delivery addresses'),
        'Open [Addresses](/accounts/addresses/) to manage saved delivery addresses.',
    ),
    CustomerFAQ(
        'How do I add or edit a delivery address?',
        ('add a delivery address', 'edit a saved address', 'change my saved address'),
        'Use [Addresses](/accounts/addresses/) to add or edit an address. Check the '
        'address carefully before placing an order.',
    ),
    CustomerFAQ(
        'How do I remove a saved address?',
        ('delete a saved address', 'remove an address from my account'),
        'Open [Addresses](/accounts/addresses/) and use the remove option beside the '
        'address you no longer need.',
    ),
    CustomerFAQ(
        'Where can I find my wishlist?',
        ('open my wishlist', 'view saved products', 'see my saved items'),
        'Open your [Wishlist](/accounts/wishlist/) to see products you have saved.',
    ),
    CustomerFAQ(
        'How do I remove an item from my wishlist?',
        ('remove a wishlist item', 'delete an item from saved products'),
        'Open [Wishlist](/accounts/wishlist/) and use the remove control on that product.',
    ),
    CustomerFAQ(
        'Where can I browse all the shops?',
        ('browse the shop directory', 'find all shops', 'see available shops'),
        'Browse the [Shop directory](/stores/shops/) to discover public shops.',
    ),
    CustomerFAQ(
        'Where can I browse products from different shops?',
        ('browse the product catalog', 'see the marketplace catalog', 'shop across stores'),
        'Explore the [Marketplace catalog](/stores/catalog/) for products listed by shops.',
    ),
    CustomerFAQ(
        'How do I search for a product?',
        ('search the store', 'find a product by name', 'use product search'),
        'Use the search box or open [Search](/search/) and enter a product name or keyword.',
    ),
    CustomerFAQ(
        'How do I browse products by category?',
        ('find products by category', 'browse product categories', 'shop a category'),
        'Open the [Marketplace catalog](/stores/catalog/) and use its category filters to '
        'narrow the products shown.',
    ),
    CustomerFAQ(
        'Where can I read the details of a product?',
        ('open product details', 'read a product description', 'see product information'),
        'Select the product from a shop or catalog to open its product page. Review the '
        'description, price, images, options, and availability before adding it to your cart.',
    ),
    CustomerFAQ(
        'How do I choose a size or product option?',
        ('select a product size', 'choose a product variant', 'pick a color or option'),
        'Open the product page and select from the options that product provides. If a '
        'needed size or option is not shown, contact the shop before ordering.',
    ),
    CustomerFAQ(
        'Where can I read customer reviews for a product?',
        ('see product ratings', 'read product reviews', 'check customer feedback on an item'),
        'Open the product page and look for its ratings and review section.',
    ),
    CustomerFAQ(
        'How can I leave a product review?',
        ('write a review for a product', 'rate a product', 'submit product feedback'),
        'Open the product page and use the review form if it is available. Sign in if asked; '
        'you can also send general feedback through [Feedback](/accounts/feedback/).',
    ),
    CustomerFAQ(
        'How can I check whether an item is in stock?',
        ('check product availability', 'is this item available', 'see if a product is in stock'),
        'Check the availability shown on the product page. If it is out of stock, use the '
        'shop contact page to ask the vendor whether it may become available again.',
    ),
    CustomerFAQ(
        'What can I do if a product is out of stock?',
        ('item is unavailable', 'product sold out', 'ask when an item will restock'),
        'Check the shop page for contact options and ask the vendor about availability. '
        'You can save the item to your [Wishlist](/accounts/wishlist/) for later.',
    ),
    CustomerFAQ(
        'How do I contact a shop about a product?',
        ('ask a vendor a product question', 'message a shop before ordering'),
        'Open the shop page and use its Contact option if available. The shop directory is '
        'at [Shops](/stores/shops/).',
    ),
    CustomerFAQ(
        'How do I add a product to my cart?',
        ('put an item in my cart', 'add an item to basket', 'buy a product'),
        'Open the product page, choose any required options, and select Add to cart. '
        'Then review your items at [Cart](/cart/).',
    ),
    CustomerFAQ(
        'Where can I view my shopping cart?',
        ('open my basket', 'see items in my cart', 'view cart contents'),
        'Open [Cart](/cart/) to review the products and quantities you have added.',
    ),
    CustomerFAQ(
        'How do I change the quantity in my cart?',
        ('increase cart quantity', 'decrease item quantity', 'edit cart item quantity'),
        'Open [Cart](/cart/) and use the quantity controls beside the item.',
    ),
    CustomerFAQ(
        'How do I remove one item from my cart?',
        ('delete a cart item', 'remove a product from the basket'),
        'Open [Cart](/cart/) and use Remove beside the product you no longer want.',
    ),
    CustomerFAQ(
        'How do I empty my cart?',
        ('clear all cart items', 'remove everything from my basket'),
        'Open [Cart](/cart/) and use its clear-cart control. This removes all items currently '
        'in the cart.',
    ),
    CustomerFAQ(
        'Why can I not add an item to my cart?',
        ('add to cart is not working', 'cart says item unavailable', 'cannot add product to basket'),
        'The item may be unavailable, out of stock, or require an option selection. Check '
        'the product page and try again; contact [support](/contact/) if it continues.',
    ),
    CustomerFAQ(
        'How do I place an order?',
        ('steps to complete a purchase', 'how to buy something', 'finish my shopping'),
        'Add available products to [Cart](/cart/), sign in, continue to checkout, enter the '
        'requested delivery details, and choose a payment option shown there.',
    ),
    CustomerFAQ(
        'Where do I enter my delivery address during checkout?',
        ('add shipping address at checkout', 'enter my delivery location', 'checkout address field'),
        'Continue from [Cart](/cart/) to checkout and enter the requested delivery details '
        'there. Your street address is used by the courier.',
    ),
    CustomerFAQ(
        'Can I add a note for the shop with my order?',
        ('leave instructions for the vendor', 'add delivery notes', 'write a note at checkout'),
        'If the checkout notes field is shown, enter your instructions there before placing '
        'the order. Avoid including passwords or payment credentials.',
    ),
    CustomerFAQ(
        'Why did the product price change in my cart?',
        ('cart price is different', 'price changed before checkout', 'new price at checkout'),
        'The checkout page checks current product prices and displays a warning if a price '
        'changed after the item was added. Review the updated total before paying.',
    ),
    CustomerFAQ(
        'How can I see the full amount before paying?',
        ('check my total before checkout', 'see order total and delivery cost'),
        'Continue to checkout and review the product subtotal, delivery charge, and total '
        'shown before submitting payment.',
    ),
    CustomerFAQ(
        'How is my delivery fee calculated?',
        (
            'why is shipping charged', 'delivery charge calculation', 'cost to deliver my order',
            'how much does delivery cost', 'what is the delivery fee', 'work out the delivery cost',
        ),
        'Delivery charges depend on the shop, destination, and items in the cart. Enter your '
        'delivery location at checkout to see the quote before paying.',
    ),
    CustomerFAQ(
        'What if my delivery location is not available at checkout?',
        ('cannot select my delivery area', 'no delivery option for my location'),
        'Check whether the location picker offers your state and LGA, and try the LGA-level '
        'option if no town is listed. If checkout still cannot quote delivery, contact the shop.',
    ),
    CustomerFAQ(
        'Do you deliver to my state?',
        (
            'delivery coverage by state', 'does the store ship to my area',
            'can this shop deliver to my state', 'do you ship to my lga',
        ),
        'Delivery coverage is shop-specific. Select the shop and enter your state and LGA at '
        'checkout to confirm whether delivery is available.',
    ),
    CustomerFAQ(
        'How long will delivery take?',
        (
            'delivery time estimate', 'when should a parcel arrive', 'shipping timeframe',
            'how many days until delivery', 'when should i expect my order',
            'how long until my order arrives',
        ),
        'Delivery time depends on the shop and destination. Check the current estimate on '
        '[Shipping policy](/shipping/) and any order updates after dispatch.',
    ),
    CustomerFAQ(
        'Can I change my delivery address after placing an order?',
        ('update address after ordering', 'change shipping address after purchase'),
        'Contact the shop or [support](/contact/) as soon as possible with your order number. '
        'An address may not be changeable after dispatch.',
    ),
    CustomerFAQ(
        'How do I track a parcel after it has shipped?',
        (
            'track a parcel after dispatch', 'use my tracking number', 'delivery tracking steps',
            'where is my parcel', 'follow my delivery', 'check parcel tracking',
        ),
        'Sign in and open [My orders](/accounts/orders/) to review order updates and any '
        'tracking number recorded for the shipment.',
    ),
    CustomerFAQ(
        'What should I do if no tracking number is shown?',
        ('tracking number is missing', 'cannot see parcel tracking'),
        'Check [My orders](/accounts/orders/) for the latest status. If the order has shipped '
        'but no tracking details appear, contact the shop or [support](/contact/) with the order number.',
    ),
    CustomerFAQ(
        'Can I cancel an order before it ships?',
        (
            'cancel an order before dispatch', 'request order cancellation',
            'how do i stop an order', 'cancel my purchase before it ships',
        ),
        'Open [My orders](/accounts/orders/) and use Cancel if it is available for that order. '
        'If you do not see the option, contact the shop or [support](/contact/) quickly.',
    ),
    CustomerFAQ(
        'Can I change an order after placing it?',
        ('edit an order after checkout', 'change items after purchase'),
        'Contact the shop or [support](/contact/) as soon as possible. Changes may not be '
        'possible after the order has been processed or shipped.',
    ),
    CustomerFAQ(
        'What should I do if my delivery is late?',
        ('parcel has not arrived on time', 'delivery delayed', 'late shipment'),
        'Check the latest status in [My orders](/accounts/orders/) and compare it with the '
        'estimate in the [Shipping policy](/shipping/). Contact support if it is overdue.',
    ),
    CustomerFAQ(
        'What if an order says delivered but I have not received it?',
        ('marked delivered but parcel missing', 'delivery says complete but nothing arrived'),
        'Check with people at your delivery address and review the order details. If you still '
        'cannot locate it, contact [support](/contact/) with your order number.',
    ),
    CustomerFAQ(
        'How do I report a damaged package or product?',
        ('received a damaged item', 'product arrived broken', 'package damaged on delivery'),
        'Take clear photos and contact [support](/contact/) with your order number and a '
        'description of the damage. Check the current [Returns policy](/returns/) for the next steps.',
    ),
    CustomerFAQ(
        'What should I do if I received the wrong item?',
        ('wrong product delivered', 'received a different item', 'item does not match my order'),
        'Keep the packaging and take photos of the item. Contact [support](/contact/) with '
        'your order number so the issue can be reviewed.',
    ),
    CustomerFAQ(
        'What if part of my order is missing?',
        ('missing item from my delivery', 'only some products arrived', 'incomplete parcel'),
        'Check the order details and package contents, then contact [support](/contact/) '
        'with your order number and the missing product name.',
    ),
    CustomerFAQ(
        'How do I request a return?',
        ('start a product return', 'send an item back', 'return something i bought'),
        'Review the current [Returns policy](/returns/) and contact support with your order '
        'number and reason for the return.',
    ),
    CustomerFAQ(
        'Which products can I return?',
        ('return eligibility rules', 'are opened items returnable', 'items excluded from returns'),
        'Return eligibility depends on the current policy and the product condition. Review '
        '[Returns policy](/returns/) before sending anything back.',
    ),
    CustomerFAQ(
        'How long do refunds take?',
        ('refund processing timeframe', 'when should a refund arrive'),
        'Refund timing depends on the payment method and the current policy. Check '
        '[Returns policy](/returns/) and contact support with your order number for a specific case.',
    ),
    CustomerFAQ(
        'How can I check the status of a refund?',
        ('refund has not arrived', 'check refund progress', 'refund status'),
        'For a refund linked to an order, ask GEM about your payment status while signed in, '
        'or contact [support](/contact/) with the order number.',
    ),
    CustomerFAQ(
        'Can I exchange an item for a different size or color?',
        ('request an exchange', 'swap an item for another size', 'exchange product color'),
        'Check the current [Returns policy](/returns/) and contact support with your order '
        'number and the option you want. Exchanges depend on availability.',
    ),
    CustomerFAQ(
        'What payment methods can I use?',
        ('ways to pay at checkout', 'available payment options', 'how can i pay'),
        'Payment methods can vary. Choose from the options actually displayed at checkout; '
        'the selected method and total are shown before you confirm.',
    ),
    CustomerFAQ(
        'What should I do if Paystack declines my payment?',
        ('paystack payment failed', 'card payment declined', 'payment was rejected'),
        'Confirm your payment details with your bank and retry from checkout. If money was '
        'debited or the problem continues, contact [support](/contact/) with the order or reference details.',
    ),
    CustomerFAQ(
        'How do I check whether an online payment went through?',
        ('payment not confirmed', 'check a payment result', 'payment is still processing'),
        'If you are signed in, ask GEM about your payment status for account-linked records. '
        'You can also contact [support](/contact/) with the order number or transaction reference.',
    ),
    CustomerFAQ(
        'What should I do if I was charged twice?',
        ('duplicate card charge', 'charged more than once', 'two charges for one purchase'),
        'Do not retry repeatedly. Keep the transaction references and contact [support](/contact/) '
        'so the charges can be checked against your order.',
    ),
    CustomerFAQ(
        'Is Pay on Delivery available for every order?',
        ('cash on delivery available', 'pay when parcel arrives', 'can i pay on delivery'),
        'Pay on Delivery is only available when checkout displays it for your order. It may '
        'be unavailable for some order combinations or totals.',
    ),
    CustomerFAQ(
        'Can I pay by bank transfer?',
        ('bank transfer payment option', 'pay using a bank transfer'),
        'Use bank transfer only if it is shown as an option at checkout, and follow the '
        'instructions displayed there.',
    ),
    CustomerFAQ(
        'Is it safe to share my payment PIN or password in chat?',
        ('send my otp to support', 'share card details in chat', 'give you my password'),
        'No. Never share your password, card security code, PIN, or one-time passcode in chat. '
        'Only enter payment details in the secure checkout flow.',
    ),
    CustomerFAQ(
        'Where can I get a receipt for my order?',
        ('download a purchase receipt', 'get proof of purchase', 'order invoice'),
        'Open [My orders](/accounts/orders/) and select the order to look for its confirmation '
        'or receipt options. You can also use the confirmation details from checkout.',
    ),
    CustomerFAQ(
        'Where do I enter a discount or promo code?',
        ('apply a coupon code', 'use a voucher at checkout', 'enter promotion code'),
        'If a promo-code field is available, enter the code at checkout and confirm the total '
        'updates before paying. Check the offer terms and expiry.',
    ),
    CustomerFAQ(
        'Why is my discount code not working?',
        ('coupon code rejected', 'promo code is invalid', 'discount not applied'),
        'Check the spelling, expiry, and any offer conditions. If the code still fails, '
        'contact [support](/contact/) before completing payment.',
    ),
    CustomerFAQ(
        'How do I contact customer support?',
        ('reach customer service', 'talk to a support agent', 'contact the help team'),
        'Use [Contact](/contact/) or send your question here. Include the order number for '
        'purchase-related help, but never include passwords or payment credentials.',
    ),
    CustomerFAQ(
        'How do I contact a vendor about an order?',
        ('message the seller about a purchase', 'reach the shop after ordering'),
        'Open the shop page and use its Contact option if available. For payment, delivery, '
        'or account issues, you can also contact [support](/contact/).',
    ),
    CustomerFAQ(
        'Where can I send feedback about the website?',
        ('submit website feedback', 'leave feedback about the store', 'report a suggestion'),
        'Use [Feedback](/accounts/feedback/) or send your suggestion through [Contact](/contact/).',
    ),
    CustomerFAQ(
        'What should I do if a page or feature is not working?',
        ('website bug', 'site page is broken', 'checkout page keeps failing'),
        'Refresh the page and try again. If the issue continues, contact [support](/contact/) '
        'with the page name, what you were doing, and any error message.',
    ),
    CustomerFAQ(
        'Where can I read the privacy policy?',
        ('how is my personal information used', 'open privacy terms', 'read privacy rules'),
        'Read the [Privacy policy](/privacy-policy/) to learn how account and order information '
        'is handled.',
    ),
    CustomerFAQ(
        'Where can I read the website terms?',
        ('terms of service', 'website terms and conditions', 'read platform terms'),
        'Read the [Terms and Conditions](/terms-conditions/) for the platform rules.',
    ),
    CustomerFAQ(
        'Can I make a wholesale or bulk purchase?',
        ('place a wholesale order', 'buy products in bulk', 'large quantity purchase'),
        'Open the shop page and contact the vendor to ask about bulk pricing and availability. '
        'Any terms should be confirmed with that shop before checkout.',
    ),
    CustomerFAQ(
        'Do you ship outside Nigeria?',
        ('international delivery', 'ship to another country', 'delivery outside nigeria'),
        'Check the current [Shipping policy](/shipping/) and the destinations available at '
        'checkout; checkout is the source for whether a destination can be served.',
    ),
)


def answer_customer_faq(message: str) -> str | None:
    """Return a customer-help answer for any chat audience, if one matches."""
    return answer_faq(message, CUSTOMER_FAQS)
